"""Plan p.9 fault table, one test per row (rows 3-8 and 10 here; rows 1-2 and 9 in
test_agent.py). Hard gate: no failure may lose the only copy."""

import json
import os
import shutil
import time
import zipfile

from tests.helpers import Workspace
from ariadne import flow, replay
from ariadne.common import MIB, AriadneError, file_digest, read_json
from ariadne.quota import breakdown
from ariadne.scan import scan_project


class TrialRestoreFaults(Workspace):
    """Row 3: truncate the test archive, or remove one unpacked file."""

    def _check_failed(self, receipt, code):
        self.assertEqual(receipt["state"], "failed")
        self.assertEqual(receipt["failure_reason"], code)
        self.assertTrue(self.root.is_dir(), "original kept")
        scan_project(self.L, "P1")  # original still scans clean
        self.assertEqual(list(self.L.archives.iterdir()), [], "no archive left to restore from")
        self.assertEqual(list(self.L.scratch.iterdir()), [], "trial folder cleared")
        with self.assertRaises(AriadneError):
            flow.create_consent(self.L, receipt["run_id"])  # no remove button

    def test_truncated_archive(self):
        os.environ["ARIADNE_FAULT"] = "truncate_archive"
        self.write_sign("PLUM 3")
        self._check_failed(self.prove(), "archive_bad")

    def test_unpacked_file_removed(self):
        os.environ["ARIADNE_FAULT"] = "drop_unpacked_file"
        self.write_sign("PLUM 3")
        self._check_failed(self.prove(), "manifest_mismatch")

    def test_archive_swapped_after_verify(self):
        receipt, consent = self.prove_and_consent()
        arch = self.L.workspace / receipt["archive_location"]
        with open(arch, "ab") as fh:
            fh.write(b"x")
        with self.assertRaises(AriadneError) as cm:
            flow.execute_removal(self.L, consent["consent_id"])
        self.assertEqual(cm.exception.code, "archive_changed")
        self.assertTrue(self.root.is_dir())


class StaleAfterVerify(Workspace):
    """Row 4: change the sign after a successful check, then use the old approval."""

    def test_old_approval_refused_then_second_word_restored(self):
        receipt, consent = self.prove_and_consent("FIG 1")
        self.write_sign("FIG 2")
        with self.assertRaises(AriadneError) as cm:
            flow.execute_removal(self.L, consent["consent_id"])
        self.assertEqual(cm.exception.code, "stale_receipt")
        self.assertEqual(cm.exception.message, "That receipt belonged to the previous version.")
        self.assertTrue(self.root.is_dir())
        self.assertEqual(flow.read_sign_file(self.root), "FIG 2")
        self.assertEqual(flow.load_receipt(self.L, receipt["run_id"])["state"], "stale")
        # the same approval cannot be used again either
        with self.assertRaises(AriadneError) as cm2:
            flow.execute_removal(self.L, consent["consent_id"])
        self.assertEqual(cm2.exception.code, "consent_used")
        # check again, approve, remove, restore: the second word comes back
        flow.discard_run_archive(self.L, receipt["run_id"])
        r2 = self.prove()
        c2 = flow.create_consent(self.L, r2["run_id"])
        flow.execute_removal(self.L, c2["consent_id"])
        self.assertFalse(self.root.exists())
        res = flow.restore_offline(self.L, r2["run_id"])
        self.assertEqual(res["sign"], "FIG 2")


class ConsentRules(Workspace):
    """Plan p.7 approve row: changed files, expiry, other folder or other task void it."""

    def test_expired(self):
        receipt, consent = self.prove_and_consent()
        path = self.L.control / "consents" / ("%s.json" % consent["consent_id"])
        c = read_json(path)
        c["expires_at"] = time.time() - 1
        path.write_text(json.dumps(c))
        with self.assertRaises(AriadneError) as cm:
            flow.execute_removal(self.L, consent["consent_id"])
        self.assertEqual(cm.exception.code, "consent_expired")
        self.assertTrue(self.root.is_dir())

    def test_other_task(self):
        _, consent = self.prove_and_consent()
        with self.assertRaises(AriadneError) as cm:
            flow.execute_removal(self.L, consent["consent_id"], task="something-else")
        self.assertEqual(cm.exception.code, "consent_task")
        self.assertTrue(self.root.is_dir())

    def test_other_run(self):
        _, consent = self.prove_and_consent()
        self.prove()  # a newer run replaces the approved one
        with self.assertRaises(AriadneError) as cm:
            flow.execute_removal(self.L, consent["consent_id"])
        self.assertEqual(cm.exception.code, "consent_run")
        self.assertTrue(self.root.is_dir())

    def test_paths_are_not_accepted(self):
        for bad in ("../x", "a/b", "", "projects/shop-app"):
            with self.assertRaises(AriadneError):
                flow.execute_removal(self.L, bad)
        self.assertTrue(self.root.is_dir())

    def test_used_once(self):
        _, consent = self.prove_and_consent()
        flow.execute_removal(self.L, consent["consent_id"])
        with self.assertRaises(AriadneError) as cm:
            flow.execute_removal(self.L, consent["consent_id"])
        self.assertEqual(cm.exception.code, "consent_used")
        self.assertEqual(len(self.events("removed")), 1)


CRASH_PROVE = """
import sys
from pathlib import Path
from ariadne.common import Layout, MIB
from ariadne import flow
flow.prove_archive(Layout(Path(sys.argv[1])), "P1", 16 * MIB)
"""

CRASH_EXECUTE = """
import sys
from pathlib import Path
from ariadne.common import Layout
from ariadne import flow
L = Layout(Path(sys.argv[1]))
flow.execute_removal(L, open(L.control / "consent-id.txt").read().strip())
"""


class CrashFaults(Workspace):
    def _crash(self, code, point):
        r = self.run_child(code, env={"ARIADNE_CRASH_AT": point})
        self.assertEqual(r.returncode, 137, r.stderr)

    def test_crash_while_writing_archive(self):
        """Row 5: original intact, half archive unusable, only this run's temp removed."""
        self.write_sign("PEAR 4")
        foreign = self.L.archives / ".tmp-run-someoneelse-x.zip"
        foreign.write_bytes(b"not ours")
        before = scan_project(self.L, "P1")["digest"]
        self._crash(CRASH_PROVE, "archive_midway")
        temps = [p.name for p in self.L.archives.iterdir()]
        self.assertTrue(any(n.startswith(".tmp-run-") and "someoneelse" not in n for n in temps), temps)
        rep = flow.reconcile(self.L)
        self.assertEqual(rep["action"], "interrupted_prove_cleaned")
        self.assertEqual(sorted(p.name for p in self.L.archives.iterdir()), [foreign.name])
        self.assertEqual(scan_project(self.L, "P1")["digest"], before)
        state = flow.load_state(self.L)
        self.assertEqual(state["phase"], "failed")
        with self.assertRaises(AriadneError):
            flow.create_consent(self.L, state["run_id"])

    def test_crash_before_trial_unpack(self):
        self.write_sign("PEAR 4")
        self._crash(CRASH_PROVE, "before_trial")
        flow.reconcile(self.L)
        self.assertTrue(self.root.is_dir())
        self.assertEqual(list(self.L.archives.glob("*.zip")), [])

    def _approved(self, word="PEAR 5"):
        receipt, consent = self.prove_and_consent(word)
        (self.L.control / "consent-id.txt").write_text(consent["consent_id"])
        return receipt, consent

    def test_crash_after_staging(self):
        """Row 6: restart finds the isolated folder, offers put back, never continues."""
        receipt, _ = self._approved()
        self._crash(CRASH_EXECUTE, "after_staging")
        self.assertFalse(self.root.exists())
        rep = flow.reconcile(self.L)
        self.assertEqual(rep["action"], "isolated_found")
        self.assertEqual(flow.load_state(self.L)["phase"], "isolated")
        flow.reconcile(self.L)  # a second restart does not continue either
        self.assertTrue((self.L.staging / receipt["run_id"] / "shop-app").is_dir())
        self.assertEqual(self.events("removed"), [])
        res = flow.put_back(self.L)
        self.assertEqual(res["how"], "renamed")
        self.assertEqual(flow.read_sign_file(self.root), "PEAR 5")
        self.assertEqual(scan_project(self.L, "P1")["digest"], receipt["manifest_digest"])

    def test_crash_during_removal_rebuilds_from_archive(self):
        receipt, _ = self._approved()
        self._crash(CRASH_EXECUTE, "after_staging")
        staged = self.L.staging / receipt["run_id"] / "shop-app"
        (staged / "logs" / "orders-2026-03.log").unlink()  # removal was half done
        flow.reconcile(self.L)
        res = flow.put_back(self.L)
        self.assertEqual(res["how"], "rebuilt_from_archive")
        self.assertEqual(scan_project(self.L, "P1")["digest"], receipt["manifest_digest"])
        self.assertFalse(staged.exists())

    def test_crash_after_remove_before_final_state(self):
        """Row 7: shows restorable, no second removal, saving counted once."""
        receipt, consent = self._approved()
        self._crash(CRASH_EXECUTE, "after_remove")
        self.assertEqual(flow.load_state(self.L)["phase"], "staged")
        rep = flow.reconcile(self.L)
        self.assertEqual(rep["action"], "removal_recorded")
        flow.reconcile(self.L)
        flow.reconcile(self.L)
        self.assertEqual(len(self.events("removed")), 1)
        with self.assertRaises(AriadneError):
            flow.execute_removal(self.L, consent["consent_id"])
        s = replay.summarize(replay._since_reset(self.events()))
        self.assertEqual(s["removed_runs"], 1)
        self.assertEqual(s["net_saved_mib"], round(receipt["net_bytes"] / MIB, 1))
        res = flow.restore_offline(self.L, receipt["run_id"])
        self.assertEqual(res["sign"], "PEAR 5")

    def test_crash_during_staging_before_move(self):
        receipt, consent = self._approved()
        state = flow.load_state(self.L)
        state.update({"phase": "staging", "staged": "staging/%s/shop-app" % receipt["run_id"]})
        flow.save_state(self.L, state)
        rep = flow.reconcile(self.L)
        self.assertEqual(rep["action"], "nothing_moved")
        self.assertTrue(self.root.is_dir())


class RestoreFaults(Workspace):
    """Row 8: no space, same name, network off."""

    def _removed(self, word="LIME 6"):
        receipt, consent = self.prove_and_consent(word)
        flow.execute_removal(self.L, consent["consent_id"])
        return receipt

    def test_no_space_keeps_archive_and_receipt(self):
        receipt = self._removed()
        filler = self.L.workspace / "fixed" / "media-library" / "filler.bin"
        free = breakdown(self.L)["free"]
        filler.write_bytes(b"\0" * (free - 100 * MIB))
        with self.assertRaises(AriadneError) as cm:
            flow.restore_offline(self.L, receipt["run_id"])
        self.assertEqual(cm.exception.code, "no_space")
        self.assertGreater(cm.exception.detail["short_bytes"], 0)
        self.assertTrue((self.L.workspace / receipt["archive_location"]).exists())
        self.assertEqual(flow.load_receipt(self.L, receipt["run_id"])["state"], "removed")
        self.assertEqual([p.name for p in self.L.projects.iterdir()], [])
        filler.unlink()
        self.assertEqual(flow.restore_offline(self.L, receipt["run_id"])["sign"], "LIME 6")

    def test_disk_too_small(self):
        receipt = self._removed()
        os.environ["ARIADNE_FAKE_DISK_FREE_MIB"] = "50"
        with self.assertRaises(AriadneError) as cm:
            flow.restore_offline(self.L, receipt["run_id"])
        self.assertEqual(cm.exception.code, "no_disk_space")

    def test_same_name_not_overwritten(self):
        receipt = self._removed()
        self.root.mkdir()
        (self.root / "mine.txt").write_text("someone else's folder")
        with self.assertRaises(AriadneError) as cm:
            flow.restore_offline(self.L, receipt["run_id"])
        self.assertEqual(cm.exception.code, "target_exists")
        self.assertEqual(cm.exception.detail["suggested"], "projects/shop-app-restored-2")
        self.assertEqual((self.root / "mine.txt").read_text(), "someone else's folder")
        res = flow.restore_offline(self.L, receipt["run_id"], cm.exception.detail["suggested"])
        self.assertEqual(res["sign"], "LIME 6")
        self.assertTrue((self.root / "mine.txt").exists())

    def test_restore_with_no_network_at_all(self):
        receipt = self._removed()
        if shutil.which("unshare") is None:
            self.skipTest("unshare not available")
        probe = self.run_child("import sys", prefix=["unshare", "-rn"])
        if probe.returncode != 0:
            self.skipTest("network namespaces not available here")
        code = (
            "import sys, json, socket, fcntl, struct\n"
            "# inside the empty network namespace: bring up loopback only (like a laptop with Wi-Fi off)\n"
            "_s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
            "_f = struct.unpack('16sH', fcntl.ioctl(_s, 0x8913, struct.pack('16sH22x', b'lo', 0))[:18])[1]\n"
            "fcntl.ioctl(_s, 0x8914, struct.pack('16sH22x', b'lo', _f | 1))\n"
            "from pathlib import Path\n"
            "from ariadne.common import Layout\n"
            "from ariadne import flow, observe\n"
            "try:\n"
            "    socket.create_connection(('1.1.1.1', 443), timeout=2); online = True\n"
            "except OSError:\n"
            "    online = False\n"
            "observe.install(); observe.begin('restore')\n"
            "L = Layout(Path(sys.argv[1]))\n"
            "rid = flow.load_state(L)['run_id']\n"
            "res = flow.restore_offline(L, rid)\n"
            "observe.end()\n"
            "print(json.dumps({'online': online, 'sign': res['sign'],\n"
            "  'remote': observe.snapshot()['phase_remote'].get('restore')}))\n")
        r = self.run_child(code, prefix=["unshare", "-rn"])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {"online": False, "sign": "LIME 6", "remote": 0})

    def test_restored_archive_damaged(self):
        receipt = self._removed()
        arch = self.L.workspace / receipt["archive_location"]
        data = bytearray(arch.read_bytes())
        data[len(data) // 2] ^= 0xFF
        arch.write_bytes(bytes(data))
        with self.assertRaises(AriadneError) as cm:
            flow.restore_offline(self.L, receipt["run_id"])
        self.assertEqual(cm.exception.code, "archive_changed")
        self.assertTrue(arch.exists())
        self.assertEqual([p.name for p in self.L.projects.iterdir()], [])


class ReplayFaults(Workspace):
    """Row 10: delete a check record or change a summary number."""

    def _recorded(self):
        receipt, consent = self.prove_and_consent("NUT 8")
        flow.compare_base(self.L, "P1")
        flow.execute_removal(self.L, consent["consent_id"])
        flow.restore_offline(self.L, receipt["run_id"])
        out = self.tmp / "replay.json"
        replay.export(self.L, out)
        return out

    def test_clean_export_verifies(self):
        out = self._recorded()
        v = replay.verify_file(out)
        self.assertTrue(v["ok"], v["lines"])
        self.assertEqual(v["numbers"]["restored_sign"], "Verified")

    def test_removed_event_fails(self):
        out = self._recorded()
        data = json.loads(out.read_text())
        data["events"] = [e for e in data["events"] if e["kind"] != "prove_done"]
        out.write_text(json.dumps(data))
        v = replay.verify_file(out)
        self.assertFalse(v["ok"])
        self.assertNotIn("Verified", set(v["numbers"].values()) - {"Not verified", "Mismatch"} or {"x"})

    def test_changed_number_fails(self):
        out = self._recorded()
        data = json.loads(out.read_text())
        data["summary"]["net_saved_mib"] = 999.0
        out.write_text(json.dumps(data))
        v = replay.verify_file(out)
        self.assertFalse(v["ok"])
        self.assertEqual(v["numbers"]["net_saved_mib"], "Mismatch")

    def test_edited_event_fails(self):
        out = self._recorded()
        data = json.loads(out.read_text())
        for e in data["events"]:
            if e["kind"] == "restored":
                e["sign"] = "FAKE"
        data["summary"]["restored_sign"] = "FAKE"
        out.write_text(json.dumps(data))
        v = replay.verify_file(out)
        self.assertFalse(v["ok"])
        self.assertFalse(v["chain_ok"])

    def test_cli_exit_code(self):
        import subprocess, sys
        out = self._recorded()
        ok = subprocess.run([sys.executable, "-m", "ariadne", "verify", str(out)],
                            capture_output=True, text=True, cwd=str(self.tmp.parent),
                            env=dict(os.environ, PYTHONPATH=str(__import__("tests.helpers").helpers.REPO)))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        data = json.loads(out.read_text())
        data["summary"]["files_checked"] = 11
        out.write_text(json.dumps(data))
        bad = subprocess.run([sys.executable, "-m", "ariadne", "verify", str(out)],
                             capture_output=True, text=True,
                             env=dict(os.environ, PYTHONPATH=str(__import__("tests.helpers").helpers.REPO)))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("FAIL", bad.stdout)


class VideoSource(Workspace):
    """Plan p.5: the preview is made from a public local video clip."""

    def test_clip_plays_back_and_damage_is_refused(self):
        from ariadne import render
        clip = self.L.fixed / "media-library" / render.CLIP_NAME
        self.assertEqual(clip.stat().st_size, render.clip_size())
        frames = render.read_clip(clip)
        self.assertEqual(len(frames), 64)
        self.assertEqual(frames[7], render.source_frame(7))
        shutil.rmtree(self.root)  # make room for the 96 MiB cache in this test workspace
        res = render.render_preview(self.L)
        self.assertEqual(res["frames"], 64)
        self.assertTrue(res["cache_released"])
        data = bytearray(clip.read_bytes())
        data[-5000:] = b""
        clip.write_bytes(bytes(data))
        with self.assertRaises(AriadneError) as caught:
            render.render_preview(self.L)
        self.assertEqual(caught.exception.code, "render_failed")
        self.assertEqual(list(self.L.render_cache.glob("*/frame-*.rgb")), [])
