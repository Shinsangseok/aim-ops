"""통합 대시보드 파일 내주기 (web.dash_file): 폴더 안의 정해진 종류 파일만 내주고, 폴더 밖은 읽지 않는다."""
import os
import tempfile
import unittest

from control import config, web


class DashFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = os.path.join(self.tmp.name, "dash")
        os.makedirs(os.path.join(root, "js"))
        for rel, body in (("index.html", "<html>"), ("js/core.js", "x=1"), ("README.md", "doc"), (".secret.js", "no")):
            with open(os.path.join(root, rel), "w") as f:
                f.write(body)
        with open(os.path.join(self.tmp.name, "outside.js"), "w") as f:
            f.write("outside")
        os.symlink(os.path.join(self.tmp.name, "outside.js"), os.path.join(root, "link.js"))
        self.old = config.DASH_DIR
        config.DASH_DIR = root

    def tearDown(self):
        config.DASH_DIR = self.old
        self.tmp.cleanup()

    def test_serves_known_files(self):
        self.assertEqual(web.dash_file("")[0], b"<html>")                 # 첫 화면
        self.assertEqual(web.dash_file("/index.html?x=1")[1], "text/html; charset=utf-8")
        self.assertEqual(web.dash_file("js/core.js")[0], b"x=1")

    def test_refuses_outside_and_unknown(self):
        for rel in ("../outside.js", "js/../../outside.js", "..%2foutside.js", "README.md", ".secret.js",
                    "link.js", "nope.js", "js", "js//core.js", "/etc/passwd"):
            self.assertIsNone(web.dash_file(rel), rel)

    def test_missing_folder(self):
        config.DASH_DIR = os.path.join(self.tmp.name, "none")
        self.assertIsNone(web.dash_file("index.html"))


if __name__ == "__main__":
    unittest.main()
