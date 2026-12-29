#!/usr/bin/env python3
"""Photo Check: what do the pictures and videos of a repository give away? A plugin for Woodpecker CI, built on ExifTool.

Reads its settings from PLUGIN_* variables. Settings, file names and files are untrusted: nothing from them is run, and
neither a setting nor what a file gives away is ever printed, because build logs are often public.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

VERSION = "1.2.0"

PICTURES = (
    ".jpg",
    ".jpeg",
    ".jpe",
    ".jfif",
    ".png",
    ".webp",
    ".heic",
    ".heif",
    ".hif",
    ".avif",
    ".tif",
    ".tiff",
    ".gif",
)
KINDS = (*PICTURES, ".dng", ".mp4", ".mov", ".m4v")
MEDIA = re.compile(r"image/(?!svg)|video/|(audio|application)/mp4")
ALWAYS_SKIPPED = {".git", "node_modules"}

PLACE = re.compile(
    r"(latitude|longt?itude|gpsposition|gpscoordinates|locationinformation)$", re.IGNORECASE
)  # DJI writes longtitude
OWNER = re.compile(r"(serialnumber|ownername)$", re.IGNORECASE)
DRONE = re.compile(r"\b(?:GPS|HOME) ?\(([^)]*)\)")  # drones write "GPS (8.64, 53.16, 18)" into the subtitles of a video
ASK = [
    "Text",
    "GPS*",
    "*Latitude",
    "*Longitude",
    "*Longtitude",
    "*GPSPosition",
    "*GPSCoordinates*",
    "*LocationInformation*",
]
ASK += ["*SerialNumber", "*OwnerName", "*DigitalSourceType", "Creator", "Artist", "By-line", "Credit", "Author"]
ASK += ["Copyright", "CopyrightNotice", "Rights", "Creator-*", "Rights-*", "Artist-*", "Copyright-*", "Author-*"]

LOOK_FOR = {
    "location": "carries the place where it was taken",
    "owner": "carries the camera's serial number or its owner's name",
}
NEED = {
    "credit": "names nobody who made it",
    "copyright": "has no copyright note",
    "ai_mark": "does not say that AI made it",
}
NAMES = {
    "credit": {"creator", "artist", "by-line", "credit", "author"},
    "copyright": {"copyright", "copyrightnotice", "rights"},
}
AI_WORDS = ("trainedalgorithmicmedia", "trainedalgorithmicdata", "compositesynthetic")
BY_HAND = ["gps:all", "xmp:gps*", "Keys:GPSCoordinates", "ItemList:GPSCoordinates", "UserData:GPSCoordinates"]
BY_HAND += ["UserData:LocationInformation"]


class Wrong(Exception):
    """A setting that can't be used."""


def setting(name: str) -> str:
    value = os.environ.get(f"PLUGIN_{name.upper()}", "").strip()
    return "" if value == "null" else value


def switch(name: str) -> bool:
    value = setting(name).lower()
    if value not in ("", "true", "false"):
        raise Wrong(f"{name} is true or false")
    return value == "true"


def words(name: str) -> list[str]:
    """A list from the YAML file. Woodpecker hands it over with commas, or as JSON."""
    value = setting(name)
    try:
        found = json.loads(value)
    except ValueError:
        found = None
    if not isinstance(found, list) or any(isinstance(word, (int, float)) for word in found):
        found = value.split(",")
    return [str(word).strip() for word in found if word is not None and str(word).strip()]


def choices(name: str, known: dict, default: tuple = ()) -> list[str]:
    found = words(name)
    if found == ["nothing"]:
        return []
    if not set(found) <= set(known):
        raise Wrong(f"{name} knows {', '.join(known)}, or nothing on its own")
    return [word for word in known if word in (found or default)]


def pattern(text: str) -> re.Pattern:
    """`static` is everything below it, `*` stays in one folder, `**` goes through all of them."""
    text = os.path.normpath(text)
    if text == ".":
        return re.compile(r"(?s:.*)")
    signs = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    inside = "".join(signs.get(part, re.escape(part)) for part in re.split(r"(\*\*/|\*\*|\*|\?)", text))
    return re.compile(f"(?s:{inside}(?:/.*)?)")


def patterns(name: str) -> list[re.Pattern]:
    return [pattern(text) for text in words(name)]


def fits(path: str, wanted: list[re.Pattern]) -> bool:
    return any(one.fullmatch(path) for one in wanted)


def printable(text: str) -> str:
    return "".join(sign if sign.isprintable() else "?" for sign in text)


def files_below(home: str, skip: list[re.Pattern]) -> list[str]:
    found, closed = [], []
    for folder, folders, names in os.walk(home, onerror=closed.append):
        folders[:] = sorted(f for f in folders if f not in ALWAYS_SKIPPED)
        found += (os.path.relpath(os.path.join(folder, name), home) for name in sorted(names))
    for folder in (os.path.relpath(error.filename, home) for error in closed):
        if not fits(folder, skip):
            raise Wrong(f"the folder {printable(folder)} can't be read. If that is fine, name it in skip")
    return found


def check_folder(home: str) -> None:
    """Nothing found has to mean that nothing is there. A closed folder or a slip in a name must not look like that."""
    if not os.access(home, os.R_OK | os.X_OK):
        raise Wrong("the workspace can't be read by the user of this container")
    if (known := os.environ.get("PHOTO_CHECK_SEES")) and not os.path.lexists(os.path.join(home, known)):
        raise Wrong("Docker looks at another folder than the agent. Is the agent itself in a container?")
    for text in words("paths"):
        place = os.path.normpath(text)
        outside = os.path.isabs(place) or place.split(os.sep)[0] == ".."
        if not re.search(r"[*?]", text) and (outside or not os.path.lexists(os.path.join(home, place))):
            raise Wrong(f"paths names {printable(text)}, and the workspace has no such file or folder")


def changed_files() -> list[str] | None:
    """The files of this push or pull request, or None when Woodpecker doesn't say (a manual run, more than 500 files)."""
    try:
        found = json.loads(os.environ.get("CI_PIPELINE_FILES") or "null")
    except ValueError:
        return None
    return [os.path.normpath(str(path)) for path in found] if found and isinstance(found, list) else None


def inside(home: str, path: str) -> bool:
    """Is this a file of the repository, also when it is a link?"""
    root, real = os.path.realpath(home), os.path.realpath(os.path.join(home, path))
    apart = ALWAYS_SKIPPED & set(path.split(os.sep))
    return not os.path.isabs(path) and not apart and real.startswith(root + os.sep) and os.path.isfile(real)


def chosen(home: str) -> list[str]:
    check_folder(home)
    paths, skip = patterns("paths"), patterns("skip")
    changed = changed_files() if switch("changed_only") else None
    found = [path for path in (files_below(home, skip) if changed is None else changed) if path.lower().endswith(KINDS)]
    found = [path for path in found if (not paths or fits(path, paths)) and not fits(path, skip)]
    return list(dict.fromkeys(path for path in found if inside(home, path)))


def odd_name(path: str) -> bool:
    """ExifTool takes one name a line, in UTF-8."""
    try:
        return "\n" in path or "\r" in path or not path.encode()
    except UnicodeEncodeError:
        return True


def exiftool(folder: str, options: list[str], paths: list[str]) -> str:
    """Names go in through a pipe, each behind ./ so that none can be an option. A config file would be code: none is read."""
    run = subprocess.run(
        ["exiftool", "-config", "", "-charset", "filename=utf8", "-@", "-"],
        input="\n".join([*options, *("./" + path for path in paths)]).encode() + b"\n",
        cwd=folder,
        env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C.UTF-8"},
        capture_output=True,
        check=False,  # it answers 1 when one file of many can't be read
    )
    return run.stdout.decode("utf-8", "replace")


def read(folder: str, paths: list[str]) -> dict[str, dict]:
    """Every copy of a tag, each with its group, also those of a clip or a second picture inside the file."""
    options = ["-json", "-n", "-a", "-G0:1", "-ee", "-q", "-q", "-m", "-Error", "-MIMEType"]
    out = exiftool(folder, options + [f"-{tag}" for tag in ASK], paths)
    return {os.path.normpath(row.pop("SourceFile")): row for row in (json.loads(out) if out.strip() else [])}


def bare(key: str) -> str:
    """XMP:XMP-dc:Rights-en is rights."""
    return re.sub(r"(-[a-z]{2,3}(-[a-z]+)?)$", "", key.rsplit(":", 1)[-1], flags=re.IGNORECASE).lower()


def is_place(tag: str, value: object) -> bool:
    """Some cameras without a fix write 0, 0. Nobody takes photos there."""
    text = re.sub(r"/\d+", "", str(value))
    found = (
        re.findall(r"L(?:at|on)=(-?[\d.]+)", text)
        if tag == "locationinformation"
        else re.findall(r"\d+(?:\.\d+)?", text)
    )
    return any(float(number.strip(".-") or 0) for number in found[:2])


def is_owner(value: object) -> bool:
    return str(value).strip().lower() not in ("undef", "n/a", "none", "unknown") and bool(str(value).strip(" 0-._"))


def tells(row: dict, name: str) -> list[str]:
    """The tags that give it away."""
    if name == "location":
        spoken = [
            k for k, v in row.items() if bare(k) == "text" and any(is_place("", said) for said in DRONE.findall(str(v)))
        ]
        return spoken + [key for key, value in row.items() if PLACE.search(bare(key)) and is_place(bare(key), value)]
    return [key for key, value in row.items() if OWNER.search(bare(key)) and is_owner(value)]


def lacks(row: dict, name: str) -> bool:
    if name == "ai_mark":
        said = [
            re.sub(r"[^a-z]", "", str(v).lower()) for key, v in row.items() if bare(key).endswith("digitalsourcetype")
        ]
        return not any(word in text for text in said for word in AI_WORDS)
    return not any(bare(key) in NAMES[name] and str(value).strip() for key, value in row.items())


def readable(row: dict | None) -> bool:
    kinds = [str(value) for key, value in (row or {}).items() if key.endswith("MIMEType")]
    return bool(kinds and MEDIA.match(kinds[0])) and not any(bare(key) == "error" for key in row or {})


def clean_one(home: str, path: str, row: dict, look_for: list[str]) -> dict | None:
    """Works on a copy outside the repository. The file is only replaced when nothing is left in the copy."""
    out = set()
    for key in (key for name in look_for for key in tells(row, name)):
        family, *group, tag = key.split(":")
        if family == "EXIF" and tag.startswith("GPS"):
            out.add("-GPS:all=")
        elif family == "MakerNotes" and "adobe-dng" not in str(row.values()):  # a raw file needs them to be developed
            out.add("-MakerNotes:all=")
        elif family != "Composite":
            out.add(f"-{(group or [family])[0]}:{tag}=")
    with tempfile.TemporaryDirectory() as folder:
        copy = "copy" + os.path.splitext(path)[1].lower()
        shutil.copyfile(os.path.join(home, path), os.path.join(folder, copy))
        exiftool(folder, ["-q", "-q", "-overwrite_original", *sorted(out)], [copy])
        after = read(folder, [copy]).get(copy)
        if not readable(after) or any(tells(after, name) for name in look_for):
            return None
        shutil.copyfile(os.path.join(folder, copy), os.path.realpath(os.path.join(home, path)))
        return after


def look(home: str, paths: list[str], clean: bool = False) -> tuple[dict[str, dict[str, str]], int]:
    """What each file gives away or lacks, by the name of the setting that asked, and how many files were cleaned."""
    look_for = choices("look_for", LOOK_FOR, ("location",))
    need, ai_pictures = choices("need", NEED), patterns("ai_pictures")
    rows = read(home, [path for path in paths if not odd_name(path)]) if paths else {}
    found, cleaned = {}, 0
    for path in paths:
        row, stuck = rows.get(path), ""
        if odd_name(path):
            found[path] = {"unreadable": "has a name that can't be checked. Please rename it."}
            continue
        if not readable(row):
            found[path] = {"unreadable": "could not be read. Is it a Git LFS pointer or a broken file?"}
            continue
        if clean and any(tells(row, name) for name in look_for):
            after = clean_one(home, path, row, look_for)
            cleaned, row, stuck = (
                cleaned + bool(after),
                after or row,
                "" if after else ", and it could not be taken out",
            )
        wanted = [name for name in NEED if name in need or (name == "ai_mark" and fits(path, ai_pictures))]
        what = {name: LOOK_FOR[name] + stuck for name in look_for if tells(row, name)}
        what |= {name: NEED[name] for name in wanted if lacks(row, name)}
        if what:
            found[path] = what
    return found, cleaned


def relative(home: str, path: str) -> str:
    """Folders can have two names, on a Mac /tmp is /private/tmp. A link to a file stays the link."""
    folder, name = os.path.split(path)
    return os.path.relpath(os.path.join(os.path.realpath(folder or home), name), os.path.realpath(home))


def command_line(home: str, arguments: list[str]) -> int:
    """photo_check.py [--look-for=…] [--need=…] [--ai-pictures=…] FILE …, one finding a line, for editors and linters."""
    paths = []
    for at, argument in enumerate(arguments):
        name, _, value = argument.partition("=")
        if argument == "--":
            paths += arguments[at + 1 :]
            break
        if name in ("--look-for", "--need", "--ai-pictures"):
            os.environ[f"PLUGIN_{name[2:].replace('-', '_').upper()}"] = value
        elif argument == "--version":
            print(f"photo-check {VERSION}")
            return 0
        elif argument in ("-h", "--help"):
            print(command_line.__doc__)
            return 0
        elif argument.startswith("-"):
            raise Wrong("this option is unknown, --help shows the known ones")
        else:
            paths.append(argument)
    paths = list(dict.fromkeys(relative(home, path) for path in paths))
    if missing := [path for path in paths if not inside(home, path)]:
        raise Wrong(f"{printable(missing[0])} is not a file in this folder")
    found, _ = look(home, paths)
    for path, what in found.items():
        print("\n".join(f"{printable(path)}: [{name}] {line}" for name, line in what.items()))
    return 1 if found else 0


def main(home: str) -> int:
    clean, warn_only = switch("clean"), switch("warn_only")
    paths = chosen(home)
    found, cleaned = look(home, paths, clean)
    if not paths:
        print("No pictures or videos to look at.")
        return 0
    for path, what in found.items():
        print(f"▶  {printable(path)}")
        print("\n".join(f"   {line}" for line in what.values()))
    print("▶  Result")
    if cleaned:
        print(f"Cleaned in this workspace: {cleaned}. The files in the repository are as they were.")
    print(f"{len(found)} of {len(paths)} files need a look." if found else f"All {len(paths)} files are fine.")
    if not clean and any(what.get("location") == LOOK_FOR["location"] for what in found.values()):
        print("The position is not printed, because this log may be public. To take it out of a file:")
        print("  exiftool -overwrite_original " + " ".join(f"'-{tag}='" for tag in BY_HAND) + " FILE")
    return 1 if found and not warn_only else 0


if __name__ == "__main__":
    try:
        sys.exit(command_line(os.getcwd(), sys.argv[1:]) if sys.argv[1:] else main(os.getcwd()))
    except Wrong as error:
        print(f"Photo Check can't start: {error}.")
        sys.exit(2)
