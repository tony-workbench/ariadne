"""Sample workspace quota (logical file sizes) and real disk checks."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Dict

from .common import MIB, AriadneError, Layout, logical_size, read_json

DEFAULT_QUOTA = 320 * MIB


def quota_bytes(layout: Layout) -> int:
    reg = read_json(layout.registry_file, {}) or {}
    return int(reg.get("quota_bytes", DEFAULT_QUOTA))


def used_bytes(layout: Layout) -> int:
    """Everything under the workspace counts: projects, fixed files, archives,
    receipts, previews, render cache, staging and the .ariadne index."""
    return logical_size(layout.workspace)


def breakdown(layout: Layout) -> Dict[str, int]:
    parts = {
        "project": logical_size(layout.projects),
        "fixed": logical_size(layout.fixed),
        "archive": logical_size(layout.archives),
        "receipts": logical_size(layout.receipts),
        "preview": logical_size(layout.preview),
        "render_cache": logical_size(layout.render_cache),
        "staging": logical_size(layout.staging),
        "index": logical_size(layout.control),
    }
    parts["used"] = sum(parts.values())
    parts["quota"] = quota_bytes(layout)
    parts["free"] = parts["quota"] - parts["used"]
    return parts


def free_bytes(layout: Layout) -> int:
    return quota_bytes(layout) - used_bytes(layout)


def disk_free(path: Path) -> int:
    """Real free bytes on the volume. ARIADNE_FAKE_DISK_FREE_MIB overrides it for
    the failure rehearsal (not enough space on the real disk)."""
    fake = os.environ.get("ARIADNE_FAKE_DISK_FREE_MIB")
    if fake is not None:
        return int(float(fake) * MIB)
    probe = path
    while not probe.exists():
        probe = probe.parent
    return shutil.disk_usage(str(probe)).free


def require_quota(layout: Layout, need: int, what: str) -> None:
    free = free_bytes(layout)
    if free < need:
        raise AriadneError(
            "no_space",
            "Not enough space in the sample workspace quota to %s." % what,
            need_bytes=need,
            free_bytes=free,
            short_bytes=need - free,
        )


def require_disk(path: Path, need: int, what: str) -> None:
    free = disk_free(path)
    if free < need:
        raise AriadneError(
            "no_disk_space",
            "Not enough free space on this disk to %s." % what,
            need_bytes=need,
            free_bytes=free,
            short_bytes=need - free,
        )
