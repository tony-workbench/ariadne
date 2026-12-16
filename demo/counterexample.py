"""Counterexample from plan page 5: a project made mostly of already-compressed media.

Its logs are swapped for 32 MiB of random-byte "photos" (random bytes do not
compress, like JPEG or MP4). The agent must prove the archive, see that the net saving is
below the goal, say "Not enough saved this time." and keep the original. No demo data is
added to make the number look better.
"""

from __future__ import annotations

import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from ariadne import agent  # noqa: E402
from ariadne.common import MIB, Layout  # noqa: E402
from ariadne.scan import refresh_root_identity  # noqa: E402
from demo.generate import generate_pristine, pristine_ok  # noqa: E402
from demo.reset import reset  # noqa: E402

SEED = 4242


MEDIA_BYTES = 32 * MIB  # small enough that the archive and the trial copy fit the free quota


def make_media_heavy(layout: Layout, rel: str = "projects/shop-app", total: int = MEDIA_BYTES) -> int:
    """Replace the order logs with incompressible media. Returns the media bytes."""
    root = layout.project_dir(rel)
    shutil.rmtree(root / "logs")
    media = root / "media"
    media.mkdir()
    rng = random.Random(SEED)
    left, n = total, 0
    while left > 0:
        size = min(left, 8 * MIB)
        (media / ("photo-%03d.jpg" % n)).write_bytes(rng.randbytes(size) if hasattr(rng, "randbytes")
                                                      else bytes(rng.getrandbits(8) for _ in range(size)))
        left -= size
        n += 1
    refresh_root_identity(layout, "P1")
    return total


def run(base: Path, need_mib: float = 16) -> dict:
    layout = Layout(base)
    make_media_heavy(layout)
    result = agent.run_agent(layout, {"need_mib": need_mib, "offline_restore": True}, backend="rules")
    r = result["receipt"] or {}
    return {
        "outcome": result["outcome"],
        "question": result.get("question"),
        "tools": [s.get("tool") for s in result["steps"]],
        "net_saved_mib": round(r.get("net_bytes", 0) / MIB, 2),
        "goal_mib": need_mib,
        "receipt_state": r.get("state"),
        "original_kept": layout.project_dir("projects/shop-app").exists(),
        "archive_kept": any(layout.archives.glob("*.zip")),
    }


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-counterexample-"))
    try:
        base = tmp / "base"
        base.mkdir()
        (base / ".ariadne-demo-base").write_text("counterexample\n")
        layout = Layout(base)
        if not pristine_ok(layout):
            generate_pristine(layout)
        reset(base)
        out = run(base)
        print(json.dumps(out, indent=1))
        return 0 if out["outcome"] == "not_enough" and out["original_kept"] else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
