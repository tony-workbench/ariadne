"""Render the preview clip: 64 raw RGB frames of 1024 x 512 into the render cache,
then an animated PNG preview (512 x 256, 64 frames).

The source footage is a local video file, fixed/media-library/shop-clip.avi
(uncompressed RGB AVI, 512 x 256, 64 frames, 8 fps). The generator draws it with
this file's code, so it can be published, and any video player that reads AVI
(for example VLC or ffmpeg) plays it. Rendering reads that file and scales each
frame up to 1024 x 512.

Order (plan p.3): write the temp frames, verify the preview, release the temp frames,
and only then report success.
"""

from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List

from .common import AriadneError, Layout, fsync_dir, new_id
from .quota import require_quota

W, H, FRAMES = 1024, 512, 64
FRAME_BYTES = W * H * 3            # 1.5 MiB
CACHE_BYTES = FRAME_BYTES * FRAMES  # 96 MiB
PW, PH = W // 2, H // 2
PREVIEW_LIMIT = 2 * 1024 * 1024
CLIP_NAME = "shop-clip.avi"
CLIP_FPS = 8
SRC_ROW = PW * 3
SRC_FRAME = SRC_ROW * PH            # 384 KiB per source frame

FONT = {  # 5 x 7 bitmap font for the clip title
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
}
TITLE = "SHOP-APP"


def _frame(i: int) -> bytearray:
    buf = bytearray(FRAME_BYTES)
    row_len = W * 3
    for y in range(H):
        sky = y < H * 3 // 5
        if sky:
            c = (40 + (y * 90) // H, 90 + (y * 80) // H, 170 + ((y + i * 2) % 60))
        else:
            c = (60 + (i * 3) % 40, 110, 70)
        buf[y * row_len:(y + 1) * row_len] = bytes(c) * W
    # moving shop front
    x0 = (i * 9) % (W - 360)
    for y in range(180, 420):
        start = y * row_len + x0 * 3
        buf[start:start + 360 * 3] = b"\xf2\xe6\xd0" * 360
    # title letters
    scale = 10
    tx = 40 + (i * 6) % 300
    ty = 60
    for k, ch in enumerate(TITLE):
        glyph = FONT[ch]
        for gy, bits in enumerate(glyph):
            for gx, bit in enumerate(bits):
                if bit != "1":
                    continue
                px = tx + k * 6 * scale + gx * scale
                py = ty + gy * scale
                for yy in range(py, py + scale):
                    s = yy * row_len + px * 3
                    buf[s:s + scale * 3] = b"\xff\xff\xff" * scale
    return buf


def _downscale(frame: bytes, filters: bool = True) -> bytes:
    rows: List[bytes] = []
    row_len = W * 3
    for y in range(0, H, 2):
        row = frame[y * row_len:(y + 1) * row_len]
        out = bytearray(PW * 3)
        out[0::3] = row[0::6]
        out[1::3] = row[1::6]
        out[2::3] = row[2::6]
        rows.append((b"\x00" if filters else b"") + bytes(out))
    return b"".join(rows)


def source_frame(i: int) -> bytes:
    """Frame i of the source clip, 512 x 256 RGB (top row first)."""
    return _downscale(_frame(i), filters=False)


def _riff(kind: bytes, data: bytes) -> bytes:
    pad = b"\x00" if len(data) % 2 else b""
    return kind + struct.pack("<I", len(data)) + data + pad


def _list(kind: bytes, body: bytes) -> bytes:
    return _riff(b"LIST", kind + body)


def write_clip(path: Path) -> int:
    """Write the 64-frame source clip as an uncompressed 24-bit RGB AVI. Returns its size."""
    per_us = 1000000 // CLIP_FPS
    avih = struct.pack("<IIIIIIIIII4I", per_us, SRC_FRAME * CLIP_FPS, 0, 0x10, FRAMES, 0, 1,
                       SRC_FRAME, PW, PH, 0, 0, 0, 0)
    strh = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"DIB ", 0, 0, 0, 0, 1, CLIP_FPS, 0,
                       FRAMES, SRC_FRAME, 0xFFFFFFFF, 0, 0, 0, PW, PH)
    strf = struct.pack("<IiiHHIIiiII", 40, PW, PH, 1, 24, 0, SRC_FRAME, 0, 0, 0, 0)
    hdrl = _list(b"hdrl", _riff(b"avih", avih) + _list(b"strl", _riff(b"strh", strh) + _riff(b"strf", strf)))
    chunks = []
    index = []
    offset = 4
    for i in range(FRAMES):
        rgb = source_frame(i)
        dib = bytearray(SRC_FRAME)
        for y in range(PH):  # DIB rows run bottom-up and hold B, G, R
            src = rgb[(PH - 1 - y) * SRC_ROW:(PH - y) * SRC_ROW]
            row = bytearray(SRC_ROW)
            row[0::3] = src[2::3]
            row[1::3] = src[1::3]
            row[2::3] = src[0::3]
            dib[y * SRC_ROW:(y + 1) * SRC_ROW] = row
        chunk = _riff(b"00db", bytes(dib))
        index.append(struct.pack("<4sIII", b"00db", 0x10, offset, SRC_FRAME))
        offset += len(chunk)
        chunks.append(chunk)
    movi = _list(b"movi", b"".join(chunks))
    body = b"AVI " + hdrl + movi + _riff(b"idx1", b"".join(index))
    blob = _riff(b"RIFF", body)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, path)
    return len(blob)


def clip_size() -> int:
    """Exact byte size of the AVI that write_clip produces."""
    hdrl = 12 + (8 + 56) + 12 + (8 + 56) + (8 + 40)
    return 12 + hdrl + 12 + FRAMES * (8 + SRC_FRAME) + 8 + 16 * FRAMES


def read_clip(path: Path) -> List[bytes]:
    """Read the source clip back as 64 frames of 512 x 256 RGB. Raises when damaged."""
    bad = AriadneError("render_failed", "The source video clip is missing or damaged.")
    try:
        blob = path.read_bytes()
    except OSError:
        raise bad from None
    if blob[:4] != b"RIFF" or blob[8:12] != b"AVI ":
        raise bad
    strf = blob.find(b"strf")
    if strf < 0:
        raise bad
    _size, width, height, _planes, bits, comp = struct.unpack("<IiiHHI", blob[strf + 8:strf + 28])
    if (width, height, bits, comp) != (PW, PH, 24, 0):
        raise bad
    frames: List[bytes] = []
    pos = blob.find(b"movi")
    if pos < 0:
        raise bad
    pos += 4
    while len(frames) < FRAMES:
        if blob[pos:pos + 4] != b"00db":
            raise bad
        (length,) = struct.unpack("<I", blob[pos + 4:pos + 8])
        dib = blob[pos + 8:pos + 8 + length]
        if length != SRC_FRAME or len(dib) != SRC_FRAME:
            raise bad
        rgb = bytearray(SRC_FRAME)
        for y in range(PH):
            row = dib[(PH - 1 - y) * SRC_ROW:(PH - y) * SRC_ROW]
            out = bytearray(SRC_ROW)
            out[0::3] = row[2::3]
            out[1::3] = row[1::3]
            out[2::3] = row[0::3]
            rgb[y * SRC_ROW:(y + 1) * SRC_ROW] = out
        frames.append(bytes(rgb))
        pos += 8 + length + (length % 2)
    return frames


def _upscale(src: bytes) -> bytes:
    """512 x 256 -> 1024 x 512 by repeating each pixel and each row."""
    rows: List[bytes] = []
    for y in range(PH):
        row = src[y * SRC_ROW:(y + 1) * SRC_ROW]
        wide = bytearray(W * 3)
        for c in range(3):
            wide[c::6] = row[c::3]
            wide[3 + c::6] = row[c::3]
        wide = bytes(wide)
        rows.append(wide)
        rows.append(wide)
    return b"".join(rows)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def build_apng(frames: List[bytes]) -> bytes:
    out = [b"\x89PNG\r\n\x1a\n",
           _chunk(b"IHDR", struct.pack(">IIBBBBB", PW, PH, 8, 2, 0, 0, 0)),
           _chunk(b"acTL", struct.pack(">II", len(frames), 0))]
    seq = 0
    for idx, frame in enumerate(frames):
        out.append(_chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, PW, PH, 0, 0, 1, 16, 0, 0)))
        seq += 1
        data = zlib.compress(_downscale(frame), 6)
        if idx == 0:
            out.append(_chunk(b"IDAT", data))
        else:
            out.append(_chunk(b"fdAT", struct.pack(">I", seq) + data))
            seq += 1
    out.append(_chunk(b"IEND", b""))
    return b"".join(out)


def verify_apng(blob: bytes) -> Dict[str, Any]:
    """Parse every chunk, check CRCs and frame data sizes. Raises when invalid."""
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise AriadneError("preview_bad", "The preview is not a PNG file.")
    pos = 8
    frames_declared = None
    fctl = 0
    data_frames = 0
    expect = PH * (1 + PW * 3)
    while pos < len(blob):
        if pos + 8 > len(blob):
            raise AriadneError("preview_bad", "The preview is cut short.")
        (length,) = struct.unpack(">I", blob[pos:pos + 4])
        kind = blob[pos + 4:pos + 8]
        data = blob[pos + 8:pos + 8 + length]
        crc = blob[pos + 8 + length:pos + 12 + length]
        if len(data) != length or len(crc) != 4:
            raise AriadneError("preview_bad", "The preview is cut short.")
        if struct.unpack(">I", crc)[0] != zlib.crc32(kind + data) & 0xFFFFFFFF:
            raise AriadneError("preview_bad", "A preview chunk is damaged.")
        if kind == b"acTL":
            frames_declared = struct.unpack(">I", data[:4])[0]
        elif kind == b"fcTL":
            fctl += 1
        elif kind in (b"IDAT", b"fdAT"):
            payload = data if kind == b"IDAT" else data[4:]
            if len(zlib.decompress(payload)) != expect:
                raise AriadneError("preview_bad", "A preview frame has the wrong size.")
            data_frames += 1
        pos += 12 + length
        if kind == b"IEND":
            break
    if not (frames_declared == fctl == data_frames == FRAMES):
        raise AriadneError("preview_bad", "The preview does not hold all 64 frames.")
    return {"frames": data_frames, "width": PW, "height": PH, "bytes": len(blob)}


def render_preview(layout: Layout) -> Dict[str, Any]:
    """Raises AriadneError('no_space', short_bytes=...) when the cache does not fit."""
    require_quota(layout, CACHE_BYTES, "hold the 96 MiB render cache")
    render_id = new_id("render")
    cache = layout.render_cache / render_id
    source = read_clip(layout.fixed / "media-library" / CLIP_NAME)
    cache.mkdir(parents=True)
    try:
        for i, src in enumerate(source):
            path = cache / ("frame-%02d.rgb" % i)
            with open(path, "wb") as fh:
                fh.write(_upscale(src))
        del source
        written = sorted(cache.iterdir())
        if len(written) != FRAMES or any(p.stat().st_size != FRAME_BYTES for p in written):
            raise AriadneError("render_failed", "Not every temp frame was written.")
        frames = [p.read_bytes() for p in written]
        blob = build_apng(frames)
        del frames
        info = verify_apng(blob)
        if len(blob) > PREVIEW_LIMIT:
            raise AriadneError("render_failed", "The preview is larger than 2 MiB.")
    finally:
        for p in cache.glob("frame-*.rgb"):
            p.unlink()
        cache.rmdir()
    layout.preview.mkdir(parents=True, exist_ok=True)
    dest = layout.preview / ("%s.png" % render_id)
    tmp = dest.with_name("." + dest.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(blob)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, dest)
    fsync_dir(dest.parent)
    verify_apng(dest.read_bytes())
    released = not cache.exists()
    return {"render_id": render_id, "preview": dest.relative_to(layout.workspace).as_posix(),
            "preview_bytes": info["bytes"], "frames": info["frames"],
            "cache_bytes": CACHE_BYTES, "cache_released": released,
            "source": "fixed/media-library/" + CLIP_NAME}


def preview_path(layout: Layout, rel: str) -> Path:
    return layout.workspace / rel
