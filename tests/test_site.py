"""The demo's own code without a browser, its backup in other tools, and the download."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import make_download

HERE = Path(__file__).resolve().parent.parent


class Site(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ariadne-site-"))
        self.addCleanup(shutil.rmtree, self.tmp)

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_demo_core(self):
        done = subprocess.run(["node", "tests/core_check.js", str(self.tmp)], cwd=HERE, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"refused": 200, "harmless": 0})
        want = json.loads((self.tmp / "want.json").read_text())
        with zipfile.ZipFile(self.tmp / "sample.zip") as z:         # the demo's backup is a real zip
            self.assertIsNone(z.testzip())
            got = {}
            for n in z.namelist():
                if not n.endswith("/"):
                    got[n] = hashlib.sha256(z.read(n)).hexdigest()
        for name, digest in want.items():
            self.assertIn(digest, [d for n, d in got.items() if n.endswith(name)], name)

    def test_nothing_is_loaded_from_elsewhere(self):
        for f in [*(HERE / "site").glob("*.*"), *(HERE / "ariadne/pages").iterdir()]:
            if f.suffix in (".html", ".css", ".js"):
                text = f.read_text(encoding="utf-8")
                self.assertEqual(re.findall(r"""(?:src=|url\(|@import|fetch\(|import\()\s*["']?(?:https?:)?//[^"')]*""", text), [], f)
        self.assertIn('url("fonts/Caveat-wght.woff2")', (HERE / "site/demo.css").read_text())
        font = (HERE / "site/fonts/Caveat-wght.woff2").read_bytes()
        self.assertEqual(hashlib.sha256(font).hexdigest(), "eaf0ef635e808df2142b036449f5225dba2163f53348445205aabebe47d33a2d")
        self.assertIn("SIL OPEN FONT LICENSE", (HERE / "site/fonts/OFL.txt").read_text())

    def test_download_runs_on_its_own(self):
        (self.tmp / "a.zip").write_bytes(make_download.build())
        self.assertEqual(make_download.build(), (self.tmp / "a.zip").read_bytes())
        with zipfile.ZipFile(self.tmp / "a.zip") as z:
            info = z.getinfo("Ariadne/Ariadne.command")
            self.assertEqual(info.external_attr >> 16 & 0o777, 0o755)
            program = self.tmp / "Ariadne.command"
            program.write_bytes(z.read(info))
        program.chmod(0o755)
        with zipfile.ZipFile(program) as z:
            program_files = {n for n in z.namelist() if n.startswith("ariadne/") and n.endswith(".py")}
            self.assertEqual(program_files, {"ariadne/" + p.name for p in (HERE / "ariadne").glob("*.py")})
            self.assertFalse([n for n in z.namelist() if "demo" in n])
            self.assertIn("ariadne/pages/folder.html", z.namelist())
        (self.tmp / "in").mkdir()
        (self.tmp / "in/a.txt").write_text("a")
        (self.tmp / "out").mkdir()
        run = [str(program)] if sys.platform == "darwin" else [sys.executable, "-I", str(program)]
        done = subprocess.run(run + ["back-up", str(self.tmp / "in"), str(self.tmp / "out")], cwd="/", capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.exists(json.loads(done.stdout)["backup"]))
        page = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from ariadne import page; "
                               "import pkgutil; print(len(pkgutil.get_data('ariadne', 'pages/' + page.FILES['/'][0])))", str(program)],
                              cwd="/", capture_output=True, text=True)
        self.assertGreater(int(page.stdout or 0), 200, page.stderr)

    def test_everything_the_page_names_is_there(self):
        html = (HERE / "site/index.html").read_text()
        for name in re.findall(r'(?:src|href)="([^"#:]+)"', html) + re.findall(r'https://tony-workbench.github.io/ariadne/([^"]+)"', html):
            if name != "Ariadne.zip":
                self.assertTrue((HERE / "site" / name).exists(), name)

    @unittest.skipUnless(os.path.exists("/bin/sh"), "needs a shell")
    def test_download_passes_over_an_old_python(self):
        """The first Python found is 3.8: it must not be used."""
        for version, used in (("3, 8", False), ("3, 9", True)):
            old = self.tmp / "python3"
            old.write_text("#!/bin/sh\n[ \"$2\" = -c ] && exec '%s' -c \"import sys; sys.version_info = (%s); $3\"\necho USED\n" % (sys.executable, version))
            old.chmod(0o755)
            script = re.sub(r"for py in .*; do", "for py in '%s'; do" % old, make_download.START.decode())
            done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True)
            self.assertEqual("USED" in done.stdout, used, done)

    def test_making_the_download_says_how_it_is_used(self):
        help_ = subprocess.run([sys.executable, str(HERE / "make_download.py"), "--help"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual((help_.returncode, "usage" in help_.stderr, list(self.tmp.glob("*help*"))), (2, True, []))
        done = subprocess.run([sys.executable, "make_download.py"], cwd=HERE, capture_output=True, text=True)
        self.assertEqual((done.returncode, "usage" in done.stderr), (2, True))

    def test_download_says_when_python_is_missing(self):
        script = make_download.START.decode().replace("/Library/", "/none/").replace("/opt/", "/none/") \
            .replace("/usr/local/", "/none/").replace("/usr/bin/python3", "/none/python3")
        done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("python.org", done.stdout)


if __name__ == "__main__":
    unittest.main()
