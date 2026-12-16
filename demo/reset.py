"""Reset the demo base folder to a fresh copy of the synthetic data.

The pristine copy is generated once (about 6 s) and then copied on every reset, so a
rehearsal reset takes about a second. Only folders inside the base folder are touched.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict

from ariadne.common import Layout, append_event
from ariadne.scan import register_item
from demo.generate import QUOTA_BYTES, generate_pristine, pristine_ok

MANAGED = ("workspace", "scratch", "remote", "not-scanned")


def reset(base: os.PathLike) -> Dict[str, Any]:
    t0 = time.time()
    layout = Layout(base)
    layout.base.mkdir(parents=True, exist_ok=True)
    marker = layout.base / ".ariadne-demo-base"
    others = [p.name for p in layout.base.iterdir()
              if p.name not in MANAGED + ("pristine", ".ariadne-demo-base", "ui-state.json")]
    if not marker.exists() and others:
        raise SystemExit("Refusing to reset %s: it is not an Ariadne demo folder." % layout.base)
    marker.write_text("Ariadne demo base folder. Everything here is synthetic.\n")
    generated = False
    if not pristine_ok(layout):
        generate_pristine(layout)
        generated = True
    # The stage polls sign.json during a reset. Publish only complete trees,
    # and leave the previous demo in place if copying the new one fails.
    with tempfile.TemporaryDirectory(dir=layout.base, prefix=".reset-") as temp:
        for name in MANAGED:
            src = layout.pristine / name
            if src.exists():
                shutil.copytree(src, Path(temp) / name)
        for name in MANAGED:
            target = layout.base / name
            if target.exists():
                shutil.rmtree(target)
            staged = Path(temp) / name
            if staged.exists():
                staged.rename(target)
    for name in ("archives", "receipts", "preview", "render-cache", "staging"):
        (layout.workspace / name).mkdir(parents=True, exist_ok=True)
    layout.scratch.mkdir(parents=True, exist_ok=True)
    register_item(layout, "P1", "projects/shop-app", quota_bytes=QUOTA_BYTES)
    info = json.loads((layout.pristine / "pristine.json").read_text())
    append_event(layout, "reset", generated=generated, generator_version=info["generator_version"],
                 seed=info["seed"])
    return {"base": str(layout.base), "generated": generated, "ms": int((time.time() - t0) * 1000)}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Reset the Ariadne demo workspace.")
    ap.add_argument("--base", default=os.environ.get("ARIADNE_HOME", "demo-workspace"))
    print(json.dumps(reset(Path(ap.parse_args().base))))
