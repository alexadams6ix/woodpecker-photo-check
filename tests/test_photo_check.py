"""Runs the plugin as Woodpecker does: a folder, PLUGIN_* variables, an exit code and a log."""

import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SCRIPT = pathlib.Path(__file__).parents[1] / "photo_check.py"
PLACE = ["-GPSLatitude=43.6532", "-GPSLatitudeRef=N", "-GPSLongitude=79.3832", "-GPSLongitudeRef=W"]
CREDIT = ["-XMP-dc:Creator=Ada Example", "-XMP-dc:Rights=Ada Example"]
AI = ["-XMP-iptcExt:DigitalSourceType=http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"]


def png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    size = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", size) + chunk(b"IDAT", zlib.compress(b"\0\1\2\3")) + chunk(b"IEND", b"")
    )


class Repository(unittest.TestCase):
    """A folder with photos, and the plugin run in it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = pathlib.Path(folder.name, "repo")
        self.home.mkdir()

    def photo(self, name: str, *notes: str) -> pathlib.Path:
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png())
        if notes:
            command = ["exiftool", "-q", "-overwrite_original", *notes, f"./{name}"]
            subprocess.run(command, cwd=self.home, check=True, capture_output=True)
        return path

    def run_plugin(self, files: object = None, extra: dict | None = None, **settings: str) -> tuple[int, str]:
        env = {"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8"} | (extra or {})
        env |= {f"PLUGIN_{name.upper()}": value for name, value in settings.items()}
        if files is not None:
            env["CI_PIPELINE_FILES"] = json.dumps(files)
        command = [sys.executable, "-I", SCRIPT]
        run = subprocess.run(command, cwd=self.home, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(run.stderr, "")
        return run.returncode, run.stdout


class PhotoCheck(Repository):
    def test_a_place_fails_the_step_and_is_not_printed(self):
        self.photo("static/a.png", *PLACE)
        self.photo("static/b.png")
        code, log = self.run_plugin()
        self.assertEqual(code, 1)
        self.assertIn("▶  static/a.png\n   carries the place where it was taken", log)
        self.assertNotIn("static/b.png", log)
        self.assertIn("1 of 2 files need a look.", log)
        self.assertNotIn("43", log)

    def test_nothing_to_say(self):
        self.photo("a.png")
        self.assertEqual(self.run_plugin(), (0, "▶  Result\nAll 1 files are fine.\n"))

    def test_an_empty_repository(self):
        self.assertEqual(self.run_plugin(), (0, "No pictures or videos to look at.\n"))

    def test_zero_zero_is_no_place(self):
        self.photo("a.png", "-GPSLatitude=0", "-GPSLongitude=0", "-GPSLatitudeRef=N", "-GPSLongitudeRef=E")
        self.assertEqual(self.run_plugin()[0], 0)

    def test_on_the_equator_is_a_place(self):
        self.photo("a.png", "-GPSLatitude=0", "-GPSLongitude=32.5", "-GPSLatitudeRef=N", "-GPSLongitudeRef=E")
        self.assertEqual(self.run_plugin()[0], 1)

    def test_the_owner_is_looked_for_when_asked(self):
        self.photo("a.png", "-EXIF:SerialNumber=SN-778899")
        self.assertEqual(self.run_plugin()[0], 0)
        code, log = self.run_plugin(look_for="location,owner")
        self.assertEqual(code, 1)
        self.assertIn("serial number", log)
        self.assertNotIn("778899", log)

    def test_credit_and_copyright(self):
        self.photo("good.png", *CREDIT)
        self.photo("bad.png")
        code, log = self.run_plugin(need="credit,copyright", look_for="nothing")
        self.assertEqual(code, 1)
        self.assertIn("▶  bad.png\n   names nobody who made it\n   has no copyright note\n", log)
        self.assertNotIn("good.png", log)

    def test_only_ai_pictures_need_the_mark(self):
        self.photo("photos/a.png")
        self.photo("ai/marked.png", *AI)
        self.photo("ai/plain.png")
        code, log = self.run_plugin(ai_pictures="ai/")
        self.assertEqual(code, 1)
        self.assertIn("▶  ai/plain.png\n   does not say that AI made it\n", log)
        self.assertIn("1 of 3 files", log)
        self.assertIn("2 of 3 files", self.run_plugin(need="ai_mark")[1])

    def test_another_source_is_no_ai_mark(self):
        self.photo("a.png", AI[0].replace("trainedAlgorithmicMedia", "digitalCapture"))
        self.assertEqual(self.run_plugin(need="ai_mark")[0], 1)

    def test_clean_takes_out_what_tells_and_leaves_the_rest(self):
        path = self.photo("a.png", *PLACE, *CREDIT, "-EXIF:SerialNumber=SN-778899")
        code, log = self.run_plugin(clean="true", look_for="location,owner", need="credit")
        self.assertEqual(code, 0, log)
        self.assertIn("Cleaned in this workspace: 1.", log)
        left = subprocess.run(["exiftool", "-a", "-G1", "-s", path], capture_output=True, text=True, check=True).stdout
        self.assertNotIn("GPS", left)
        self.assertNotIn("SerialNumber", left)
        self.assertIn("Ada Example", left)

    def test_a_video_is_read_and_cleaned(self):
        video = self.home / "place.mov"
        shutil.copy(pathlib.Path(__file__).with_name("place.mov"), video)
        code, log = self.run_plugin()
        self.assertEqual(code, 1)
        self.assertIn("carries the place", log)
        self.assertEqual(self.run_plugin(clean="true")[0], 0)
        self.assertNotIn(b"43.65", video.read_bytes())

    def test_the_command_in_the_log_works(self):
        shutil.copy(pathlib.Path(__file__).with_name("place.mov"), self.home / "FILE.mov")
        self.photo("FILE.png", *PLACE)
        command = self.run_plugin()[1].splitlines()[-1].strip()
        for name in ("FILE.mov", "FILE.png"):
            subprocess.run(
                command.replace(" FILE", f" {name}"), shell=True, cwd=self.home, check=True, capture_output=True
            )
        self.assertEqual(self.run_plugin()[0], 0)

    def test_clean_does_not_touch_other_files(self):
        path = self.photo("a.png", *CREDIT)
        before = path.read_bytes()
        self.photo("b.png", *PLACE)
        self.run_plugin(clean="true")
        self.assertEqual(path.read_bytes(), before)

    def test_warn_only(self):
        self.photo("a.png", *PLACE)
        code, log = self.run_plugin(warn_only="true")
        self.assertEqual(code, 0)
        self.assertIn("carries the place", log)

    def test_paths_and_skip(self):
        for name in ("static/a.png", "static/deep/b.png", "static2/c.png", "docs/d.png", "node_modules/e.png"):
            self.photo(name, *PLACE)
        self.assertIn("4 of 4", self.run_plugin()[1])
        self.assertIn("2 of 2", self.run_plugin(paths="static/")[1])
        self.assertIn("3 of 3", self.run_plugin(paths='["./static", "docs/*.png"]')[1])
        self.assertIn("3 of 3", self.run_plugin(paths=".", skip="docs")[1])

    def test_changed_only(self):
        self.photo("old.png", *PLACE)
        self.photo("new.png", *PLACE)
        code, log = self.run_plugin(["new.png", "gone.png", "README.md"], changed_only="true")
        self.assertEqual(code, 1)
        self.assertIn("1 of 1", log)
        self.assertNotIn("old.png", log)
        self.assertEqual(self.run_plugin(["README.md"], changed_only="true")[0], 0)
        self.assertIn("2 of 2", self.run_plugin([], changed_only="true")[1])
        self.assertIn("2 of 2", self.run_plugin(changed_only="true")[1])

    def test_nothing_outside_the_repository_is_read(self):
        outside = self.home.parent / "outside.png"
        outside.write_bytes(self.photo("a.png", *PLACE).read_bytes())
        (self.home / "a.png").unlink()
        (self.home / "link.png").symlink_to(outside)
        self.assertIn("No pictures", self.run_plugin()[1])
        self.assertIn("No pictures", self.run_plugin(["../outside.png", "link.png"], changed_only="true")[1])

    def test_strange_names(self):
        for name in ("-execute.png", "$(id) `x`.png", " a ;b|.png", "été 写真.png", "#[CSTR].png", "%d.png"):
            self.photo("odd/" + name, *PLACE)
            self.photo(name)
            os.replace(self.home / "odd" / name, self.home / name)
        code, log = self.run_plugin()
        self.assertEqual(code, 1)
        self.assertIn("6 of 6", log)
        self.assertIn("été 写真.png", log)

    def test_a_config_file_in_the_repository_is_not_run(self):
        self.photo("a.png")
        (self.home / ".ExifTool_config").write_text('open(F, ">ran"); 1;')
        self.run_plugin()
        self.assertFalse((self.home / "ran").exists())

    def test_what_is_no_picture_is_said(self):
        (self.home / "lfs.png").write_text("version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 12\n")
        (self.home / "empty.jpg").touch()
        code, log = self.run_plugin()
        self.assertEqual(code, 1)
        self.assertEqual(log.count("could not be read"), 2)

    def test_wrong_settings_are_named(self):
        self.photo("a.png")
        for settings in ({"look_for": "gps"}, {"need": "credits"}, {"clean": "yes"}, {"look_for": "location,nothing"}):
            code, log = self.run_plugin(**settings)
            self.assertEqual(code, 2, settings)
            self.assertTrue(log.startswith("Photo Check can't start: "), log)


class CommandLine(Repository):
    """One finding a line, as editors and linters read it."""

    def lines(self, *arguments: str) -> tuple[int, list[str]]:
        env = {"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8"}
        run = subprocess.run(
            [sys.executable, "-I", SCRIPT, *arguments],
            cwd=self.home,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(run.stderr, "")
        return run.returncode, run.stdout.splitlines()

    def test_one_finding_a_line(self):
        self.photo("photos/a.png", *PLACE)
        self.photo("photos/b.png", *CREDIT)
        said = "photos/a.png: [location] carries the place where it was taken"
        self.assertEqual(self.lines("photos/a.png", "photos/b.png"), (1, [said]))
        self.assertEqual(self.lines(str(self.home / "photos/a.png")), (1, [said]))
        self.assertEqual(self.lines("photos/b.png"), (0, []))

    def test_options(self):
        self.photo("a.png", *PLACE)
        self.photo("ai/b.png", *CREDIT)
        self.assertEqual(
            self.lines("--look-for=nothing", "--need=credit,copyright", "--ai-pictures=ai", "a.png", "ai/b.png"),
            (
                1,
                [
                    "a.png: [credit] names nobody who made it",
                    "a.png: [copyright] has no copyright note",
                    "ai/b.png: [ai_mark] does not say that AI made it",
                ],
            ),
        )

    def test_what_is_not_a_photo_of_this_folder(self):
        (self.home / "broken.png").write_text("version https://git-lfs.github.com/spec/v1")
        code, said = self.lines("broken.png")
        self.assertEqual((code, said[0][:26]), (1, "broken.png: [unreadable] c"))
        (self.home.parent / "outside.png").write_bytes(png())
        (self.home / "link.png").symlink_to("../outside.png")
        for wrong in ("missing.png", "../outside.png", "link.png", "--what"):
            code, said = self.lines(wrong)
            self.assertEqual(code, 2)
            self.assertIn("can't start", said[0])

    def test_a_name_that_looks_like_an_option(self):
        self.photo("--need=credit.png", *PLACE)
        self.assertEqual(self.lines("--", "--need=credit.png")[0], 1)


if __name__ == "__main__":
    unittest.main()
