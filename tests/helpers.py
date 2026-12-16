"""Shared fixtures: a fresh demo workspace per test, built from one cached pristine copy."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from ariadne import flow  # noqa: E402
from ariadne.common import MIB, Layout, read_events  # noqa: E402
from demo.generate import generate_pristine, pristine_ok  # noqa: E402
from demo.reset import reset  # noqa: E402

CACHE = Path(os.environ.get("ARIADNE_TEST_CACHE", Path(tempfile.gettempdir()) / "ariadne-test-cache"))


def _pristine_cache() -> Path:
    layout = Layout(CACHE)
    if not pristine_ok(layout):
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / ".ariadne-demo-base").write_text("test cache\n")
        generate_pristine(layout)
    return layout.pristine


class Workspace(unittest.TestCase):
    """Each test gets its own base folder with a fresh copy of the synthetic data."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ariadne-test-"))
        self.base = self.tmp / "base"
        self.base.mkdir()
        (self.base / ".ariadne-demo-base").write_text("test\n")
        os.symlink(_pristine_cache(), self.base / "pristine")
        reset(self.base)
        self.L = Layout(self.base)
        self.root = self.L.project_dir("projects/shop-app")
        for k in ("ARIADNE_CRASH_AT", "ARIADNE_FAULT", "ARIADNE_FAKE_DISK_FREE_MIB"):
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        for k in ("ARIADNE_CRASH_AT", "ARIADNE_FAULT", "ARIADNE_FAKE_DISK_FREE_MIB"):
            os.environ.pop(k, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # helpers
    def write_sign(self, word: str) -> None:
        (self.root / "sign.json").write_text('{\n "text": "%s"\n}' % word)

    def prove(self, need_mib: float = 16):
        return flow.prove_archive(self.L, "P1", int(need_mib * MIB))

    def prove_and_consent(self, word: str = "KIWI 7"):
        self.write_sign(word)
        receipt = self.prove()
        self.assertEqual(receipt["state"], "verified", receipt)
        consent = flow.create_consent(self.L, receipt["run_id"])
        return receipt, consent

    def events(self, kind=None):
        ev = read_events(self.L.events_file)
        return [e for e in ev if kind is None or e["kind"] == kind]

    def run_child(self, code: str, env=None, prefix=None):
        """Run Python code in a child process against this workspace (for crashes and
        network isolation)."""
        full_env = dict(os.environ, PYTHONPATH=str(REPO))
        full_env.update(env or {})
        cmd = (prefix or []) + [sys.executable, "-c", code, str(self.base)]
        return subprocess.run(cmd, env=full_env, capture_output=True, text=True, timeout=120)
