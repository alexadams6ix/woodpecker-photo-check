#!/usr/bin/env python3
"""Photo Check: what do the pictures and videos of a repository give away? A plugin for Woodpecker CI, built on ExifTool.

Reads its settings from PLUGIN_* variables. Settings and files are untrusted: nothing from them is run, links are not
followed, and what a file gives away is named but never printed, because build logs are often public.
"""

import fnmatch
import json
import os
import subprocess
import sys

PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif", ".jxl", ".tif", ".tiff", ".gif", ".dng")
KINDS = (*PICTURES, ".mp4", ".mov", ".m4v")
ALWAYS_SKIPPED = {".git", "node_modules"}
# setting: (what the log says, the tags that tell, the tags that `clean` takes out)
TELLS = {
    "location": (
        "carries the place where it was taken",
        ["GPSLatitude", "GPSLongitude", "GPSPosition", "GPSCoordinates", "GPSDestLatitude", "LocationInformation"],
        ["gps:all", "xmp:gps*", "Keys:GPSCoordinates", "ItemList:GPSCoordinates", "UserData:GPSCoordinates"]
        + ["UserData:LocationInformation", "Keys:LocationInformation"],
    ),
    "owner": (
        "carries the camera's serial number or its owner's name",
        ["OwnerName", "CameraOwnerName", "SerialNumber", "InternalSerialNumber", "LensSerialNumber"]
        + ["CameraSerialNumber", "BodySerialNumber"],
        ["OwnerName", "SerialNumber", "LensSerialNumber", "CameraSerialNumber", "xmp:SerialNumber", "xmp:OwnerName"]
        + ["MakerNotes:all"],
    ),
}
NEEDS = {
    "credit": ("names nobody who made it", ["Creator", "Artist", "By-line", "Credit"]),
    "copyright": ("has no copyright note", ["Copyright", "CopyrightNotice", "Rights"]),
    "ai_mark": ("does not say that AI made it", ["*DigitalSourceType"]),
}
AI_WORDS = ("trainedalgorithmicmedia", "compositesynthetic", "algorithmicallyenhanced", "algorithmicmedia")


class Wrong(Exception):
    """A setting that can't be used."""


def setting(name: str) -> str:
    return os.environ.get(f"PLUGIN_{name.upper()}", "").strip()


def switch(name: str) -> bool:
    value = setting(name).lower()
    if value not in ("", "true", "false"):
        raise Wrong(f"{name} is true or false, not {printable(value)}")
    return value == "true"


def words(name: str, default: str = "") -> list[str]:
    """A list from the YAML file. Woodpecker hands it over with commas, or as JSON."""
    value = setting(name) or default
    found = json.loads(value) if value.startswith("[") else value.split(",")
    return [str(word).strip() for word in found if str(word).strip()]


def choices(name: str, known: dict, default: str = "") -> list[str]:
    found = words(name, default)
    for word in found:
        if word not in known and word != "nothing":
            raise Wrong(f"{name} knows {', '.join(known)}, not {printable(word)}")
    return [word for word in found if word in known]


def printable(text: str) -> str:
    return "".join(sign if sign.isprintable() else "?" for sign in text)


def fits(path: str, patterns: list[str]) -> bool:
    """`static/team` means everything below it; in `static/*.jpg` the star also stands for folders."""
    return any(path == p or path.startswith(p + "/") or fnmatch.fnmatchcase(path, p) for p in patterns)


def files_below(home: str) -> list[str]:
    found = []
    for folder, folders, names in os.walk(home):
        folders[:] = sorted(f for f in folders if f not in ALWAYS_SKIPPED)
        found += (os.path.relpath(os.path.join(folder, name), home) for name in sorted(names))
    return found


def changed_files() -> list[str] | None:
    """The files of this push or pull request, or None when Woodpecker doesn't say (a manual run, more than 500 files)."""
    try:
        found = json.loads(os.environ.get("CI_PIPELINE_FILES") or "null")
    except ValueError:
        return None
    return [os.path.normpath(str(path)) for path in found] if found else None


def chosen(home: str) -> list[str]:
    paths = [os.path.normpath(path) for path in words("paths")]
    skip = [os.path.normpath(path) for path in words("skip")]
    changed = changed_files() if switch("changed_only") else None
    found = []
    for path in files_below(home) if changed is None else changed:
        whole = os.path.join(home, path)
        inside = os.path.realpath(whole) == os.path.join(os.path.realpath(home), path)  # no links, nothing outside
        if os.path.splitext(path)[1].lower() not in KINDS or not inside or not os.path.isfile(whole):
            continue
        if (not paths or "." in paths or fits(path, paths)) and not fits(path, skip):
            found.append(path)
    return found


def exiftool(home: str, options: list[str], paths: list[str]) -> str:
    """Names go in through a pipe, each behind ./ so that none can be an option. A config file would be code: none is read."""
    lines = [*options, *("./" + path for path in paths)]
    run = subprocess.run(
        ["exiftool", "-config", "", "-charset", "filename=utf8", "-@", "-"],
        input="\n".join(lines) + "\n",
        cwd=home,
        check=False,  # it answers 1 when one file of many can't be read
        capture_output=True,
        text=True,
        errors="replace",
    )
    return run.stdout


def read(home: str, paths: list[str]) -> dict[str, dict]:
    tags = {tag for _, tells, _ in TELLS.values() for tag in tells} | {
        tag for _, tags in NEEDS.values() for tag in tags
    }
    out = exiftool(home, ["-json", "-n", "-q", "-q", "-m", "-MIMEType", *sorted(f"-{tag}" for tag in tags)], paths)
    found = json.loads(out) if out.strip() else []
    return {os.path.normpath(row["SourceFile"]): row for row in found}


def says(row: dict, tags: list[str]) -> list:
    if tags[0].startswith("*"):
        return [value for tag, value in row.items() if tag.endswith(tags[0][1:])]
    return [row[tag] for tag in tags if str(row.get(tag, "")).strip() not in ("", "undef", "nan")]


def tells(row: dict, name: str) -> bool:
    values = says(row, TELLS[name][1])
    # Some cameras without a fix write 0, 0. Nobody takes photos there.
    return any(value != 0 and str(value) not in ("0 0", "0 0 0") for value in values)


def lacks(row: dict, name: str) -> bool:
    values = says(row, NEEDS[name][1])
    if name == "ai_mark":
        return not any(word in str(value).lower() for value in values for word in AI_WORDS)
    return not values


def look(row: dict | None, path: str, look_for: list[str], need: list[str], ai_pictures: list[str]) -> list[str]:
    if row is None or not str(row.get("MIMEType")).startswith(("image/", "video/")):
        return ["could not be read. Is it a Git LFS pointer or a broken file?"]
    wanted = need + (["ai_mark"] if ai_pictures and fits(path, ai_pictures) and "ai_mark" not in need else [])
    return [TELLS[n][0] for n in look_for if tells(row, n)] + [NEEDS[n][0] for n in wanted if lacks(row, n)]


def main(home: str) -> int:
    look_for = choices("look_for", TELLS, "location")
    need = choices("need", NEEDS)
    ai_pictures = [os.path.normpath(path) for path in words("ai_pictures")]
    clean, warn_only = switch("clean"), switch("warn_only")

    paths = [path for path in chosen(home) if "\n" not in path and "\r" not in path]
    if not paths:
        print("No pictures or videos to look at.")
        return 0
    rows = read(home, paths)
    if clean:
        telling = [path for path in paths if path in rows and any(tells(rows[path], name) for name in look_for)]
        if telling:
            out = [f"-{tag}=" for name in look_for for tag in TELLS[name][2]]
            # Raw files need their maker notes to be developed.
            for raw in (True, False):
                part = [path for path in telling if path.lower().endswith(".dng") == raw]
                tags = [tag for tag in out if not (raw and tag.startswith("-MakerNotes"))]
                if part:
                    exiftool(home, ["-q", "-q", "-m", "-P", "-overwrite_original", *tags], part)
            rows |= read(home, telling)
            left = [path for path in telling if any(tells(rows[path], name) for name in look_for)]
            print(
                f"Cleaned in this workspace: {len(telling) - len(left)}. The files in the repository are as they were."
            )

    found = {path: look(rows.get(path), path, look_for, need, ai_pictures) for path in paths}
    wrong = {path: what for path, what in found.items() if what}
    for path, what in wrong.items():
        print(f"▶  {printable(path)}")
        print("\n".join(f"   {line}" for line in what))
    print("▶  Result")
    print(f"{len(wrong)} of {len(paths)} files need a look." if wrong else f"All {len(paths)} files are fine.")
    if any(TELLS["location"][0] in what for what in wrong.values()):
        print("The coordinates are not printed, because this log may be public. To take them out of a file:")
        print("  exiftool -gps:all= -xmp:gps*= -overwrite_original FILE")
    return 1 if wrong and not warn_only else 0


if __name__ == "__main__":
    try:
        sys.exit(main(os.getcwd()))
    except (Wrong, ValueError) as error:
        print(f"Photo Check can't start: {error}")
        sys.exit(2)
