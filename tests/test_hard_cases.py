"""Files, settings and names that are meant to slip through, or that did in an earlier version."""

import os
import pathlib
import shutil
import struct
import unittest
import zlib

from tests.test_photo_check import PLACE, Repository

CANNOT = "carries the place where it was taken, and it could not be taken out"


class Settings(Repository):
    def test_the_value_of_a_wrong_setting_is_not_repeated(self):
        self.photo("a.png")
        for name in ("look_for", "need", "clean", "warn_only", "changed_only"):
            code, log = self.run_plugin(**{name: "TokenValue"})
            self.assertEqual(code, 2)
            self.assertNotIn("tokenvalue", log.lower())

    def test_empty_settings_mean_the_default(self):
        self.photo("a.png", *PLACE)
        for value in ("", "[]", ",", "null", "[null]"):
            self.assertIn("1 of 1", self.run_plugin(look_for=value, paths=value, clean="null")[1], value)

    def test_patterns(self):
        for name in ("hero.png", "content/a.png", "content/x/y/b.png", "[slug]/c.png", "img/deep/d.png"):
            self.photo(name, *PLACE)
        cases = {"content/**/*.png": 2, "**/*.png": 5, "*.png": 1, "img/*.png": 0, "[slug]/c.png": 1}
        cases |= {"[slug],img": 2, "content/?.png": 1, "./": 5, "hero.png": 1, "**": 5}
        for paths, count in cases.items():
            log = self.run_plugin(paths=paths)[1]
            self.assertIn(f"{count} of {count} files" if count else "No pictures", log, paths)
        self.assertIn("No pictures", self.run_plugin(skip=".")[1])
        self.assertIn("5 of 5", self.run_plugin(look_for="nothing", ai_pictures="./")[1])


class NothingFound(Repository):
    """No picture found has to mean that there is none."""

    def test_a_name_that_is_not_there(self):
        self.photo("static/a.png", *PLACE)
        for paths in ("statik", "static,statik", '["static\n"]', "/static", "/etc", "../repo"):
            code, log = self.run_plugin(paths=paths)
            self.assertEqual((code, "no such file or folder" in log), (2, True), paths)
        self.assertEqual(self.run_plugin(paths="statik/**")[0], 0)

    @unittest.skipIf(os.getuid() == 0, "root reads everything")
    def test_a_folder_that_is_closed(self):
        self.photo("static/a.png")
        closed = self.home / "static" / "private"
        closed.mkdir()
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        code, log = self.run_plugin()
        self.assertEqual(code, 2)
        self.assertIn("static/private can't be read", log)
        self.assertEqual(self.run_plugin(skip="static/private")[0], 0)
        self.home.chmod(0o300)
        self.addCleanup(self.home.chmod, 0o700)
        self.assertIn("workspace can't be read", self.run_plugin(changed_only="true")[1])

    def test_docker_looks_at_another_folder(self):
        self.photo("a.png")
        self.assertEqual(self.run_plugin(extra={"PHOTO_CHECK_SEES": "a.png"})[0], 0)
        code, log = self.run_plugin(extra={"PHOTO_CHECK_SEES": "package.json"})
        self.assertEqual((code, "another folder" in log), (2, True))


class Tags(Repository):
    def test_a_zero_in_one_place_does_not_hide_the_other(self):
        zero = ["-EXIF:GPSLatitude=0", "-EXIF:GPSLongitude=0", "-EXIF:GPSLatitudeRef=N", "-EXIF:GPSLongitudeRef=E"]
        self.photo("a.png", *zero, "-XMP-exif:GPSLatitude=43.6532", "-XMP-exif:GPSLongitude=-79.3832")
        self.assertEqual(self.run_plugin()[0], 1)
        self.assertEqual(self.run_plugin(clean="true")[0], 0)

    def test_places_outside_the_usual_tags(self):
        self.photo("drone.png", "-XMP-drone-dji:GPSLongtitude=-79.3832")
        self.photo("iptc.png", "-XMP-iptcExt:LocationCreated={GPSLatitude=43.6532,GPSLongitude=-79.3832}")
        self.assertIn("2 of 2", self.run_plugin()[1])
        self.assertEqual(self.run_plugin(clean="true")[0], 0)

    def test_the_accuracy_of_a_position_is_no_error(self):
        self.photo("iphone.png", *PLACE, "-GPSHPositioningError=7.9")
        self.assertIn("carries the place", self.run_plugin()[1])

    def test_a_serial_number_of_zeros_is_none(self):
        self.photo("a.png", "-EXIF:LensSerialNumber=0000000000")
        self.assertEqual(self.run_plugin(look_for="owner")[0], 0)

    def test_credit_in_another_language_or_format(self):
        self.photo("a.png", "-XMP-dc:Rights-fr=Ada Exemple", "-PNG:Author=Ada Example")
        self.assertEqual(self.run_plugin(need="credit,copyright")[0], 0)

    def test_what_cannot_be_taken_out_is_said_and_the_file_stays(self):
        path = self.photo("a.png")
        # A text note that ExifTool reads but does not write.
        note = b"tEXtexif:GPSLatitude\x0043/1, 39/1, 11/1"
        chunk = struct.pack(">I", len(note) - 4) + note + struct.pack(">I", zlib.crc32(note))
        before = path.read_bytes()[:33] + chunk + path.read_bytes()[33:]
        path.write_bytes(before)
        code, log = self.run_plugin(clean="true")
        self.assertEqual(code, 1)
        self.assertIn(CANNOT, log)
        self.assertEqual(path.read_bytes(), before)

    def test_a_drone_video_with_the_position_in_its_subtitles(self):
        video = self.home / "drone.mp4"
        shutil.copy(pathlib.Path(__file__).with_name("drone.mp4"), video)
        self.assertEqual(self.run_plugin()[0], 1)
        self.assertIn(CANNOT, self.run_plugin(clean="true")[1])


class Names(Repository):
    def test_a_link_inside_the_repository_is_looked_at(self):
        self.photo("raw.png", *PLACE).rename(self.home / "raw.dat")
        (self.home / "static").mkdir()
        (self.home / "static/photo.png").symlink_to("../raw.dat")
        self.assertIn("static/photo.png", self.run_plugin()[1])
        self.assertEqual(self.run_plugin(clean="true")[0], 0)
        self.assertTrue((self.home / "static/photo.png").is_symlink())
        self.assertIn("All 1 files", self.run_plugin()[1])

    def test_cleaning_writes_nothing_outside(self):
        self.photo("a.png", *PLACE)
        outside = self.home.parent / "written"
        (self.home / "a.png_exiftool_tmp").symlink_to(outside)
        self.assertEqual(self.run_plugin(clean="true")[0], 0)
        self.assertFalse(outside.exists())

    def test_names_that_exiftool_cannot_take_are_reported(self):
        self.photo("a.png").rename(self.home / "a\nb.png")
        code, log = self.run_plugin()
        self.assertEqual(code, 1)
        self.assertIn("▶  a?b.png\n   has a name that can't be checked", log)

    def test_changed_files_are_not_trusted(self):
        outside = self.home.parent / "outside.png"
        outside.write_bytes(self.photo("node_modules/a.png", *PLACE).read_bytes())
        self.photo("a.png", *PLACE)
        listed = ["node_modules/a.png", str(outside), "a.png", "./a.png", 7]
        self.assertIn("1 of 1", self.run_plugin(listed, changed_only="true")[1])
        self.assertIn("1 of 1", self.run_plugin("a.png", changed_only="true")[1])

    def test_perl_is_not_loaded_from_the_repository(self):
        self.photo("a.png")
        (self.home / "Evil.pm").write_text('open(F, ">ran"); 1;')
        self.assertEqual(self.run_plugin(extra={"PERL5OPT": "-I. -MEvil"})[0], 0)
        self.assertFalse((self.home / "ran").exists())


if __name__ == "__main__":
    unittest.main()
