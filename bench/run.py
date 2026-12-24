"""The benchmark: made-up folders in fifteen sets, fourteen of them written
by separate AI agents that had not seen the rules or the code.

    python3 bench/run.py bench/*.json

For each folder: build it in a temporary place, look at it, back it up, compare it
before and after, and unpack backups that were damaged at random places. What can come back is made again
by the real npm, ditto and unzip; where one of them is missing, nothing is said of its folders.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import plistlib
import random
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
import zipfile
from importlib.util import MAGIC_NUMBER
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ariadne import appledouble, archive, bring, check, facts, lock, meta, npm  # noqa: E402
from ariadne.common import AriadneError  # noqa: E402
from ariadne.scan import scan_tree  # noqa: E402
from tests.helpers import tree_state  # noqa: E402

CODES = {"fifo": "special", "hardlink_outside": "hard_link", "sticky": "special_mode"}      # a name with an accent is kept as it is

MAC_ONLY = {"tag", "fork", "acl", "hidden", "locked", "comment", "attribute"}
REPLACEABLE = {"cache", "rebuild", "installer", "logs"}


def replaceable(expect) -> bool:
    """Whether the writer says that the whole folder can be had again. Older sets name kinds instead."""
    return expect["again"] if "again" in expect else set(expect["kinds"]) <= REPLACEABLE and not expect["personal"]


def build(case, base: Path) -> Path:
    """Contents are filler unless the case gives a text. Every file and folder gets the age the case says."""
    root, rng = base / case["name"], random.Random(case["id"])
    root.mkdir()
    now = time.time()
    arrived = {}

    def put(p: Path, raw: bytes, years: float, added=None) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        os.utime(p, (now, now - years * 31557600))
        here, at = p.parent, now - (years if added is None else added) * 31557600
        while here != base:     # a new name changes the date of the folder it is put in
            arrived[here] = max(arrived.get(here, 0), at)
            here, at = here.parent, now - years * 31557600

    asked = case.get("npm")
    packed = {n: starter(asked, n, v) for n, v in asked["packages"].items()} if asked else {}
    for n, files in packed.items():
        for name, raw in files.items():
            put(root / n / name, raw, asked.get("years", 1))
    beside = [{"path": b} if isinstance(b, str) else b for b in case.get("beside", [])]
    for b in beside:
        if "zip" not in b:
            put(base / b["path"], b.get("text", "x").encode(), b.get("years", 1))
    for f in case["files"]:
        for n in range(1, f.get("count", 1) + 1):
            p = root / ours(case, f["path"].replace("{n}", "%03d" % n))
            if "text" in f:
                raw = f["text"].encode()
            elif "compiled_from" in f:
                raw = compiled(base / f["compiled_from"])
            else:
                raw = rng.randbytes(f["size"]) if rng.random() < .5 else (b"line of text %d\n" % n * (f["size"] // 14 + 1))[:f["size"]]
            put(p, raw, f.get("years", 1), f.get("added"))
            for package, inside in packed.items():
                if f.get("packed") and p.is_relative_to(root / package):
                    inside[str(p.relative_to(root / package))] = raw
    if asked:
        install(case, packed, root, put)
    for here, at in arrived.items():
        os.utime(here, (now, at))
    for b in beside:
        if "zip" in b:
            pack(b, root, base)
    for e in case.get("extras", []):
        extra(root, base, {k: ours(case, v) for k, v in e.items()})
    return root


def ours(case, path: str) -> str:
    """The Python of a case is the one that runs this."""
    return path.replace("cpython-312", sys.implementation.cache_tag) if any(f["path"] == path and "compiled_from" in f for f in case["files"]) else path


def compiled(source: Path) -> bytes:
    """What Python keeps of it. A text that is no Python cannot be compiled; such a file is only made to look like it."""
    st, made = source.stat(), source.with_name(source.name + ".made")
    subprocess.run([sys.executable, "-I", "-S", "-c", "import py_compile, sys; py_compile.compile(sys.argv[1], sys.argv[2], doraise=True)",
                    str(source), str(made)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)      # in another Python: some texts end it
    try:
        return made.read_bytes()
    except OSError:
        return MAGIC_NUMBER + struct.pack("<3I", 0, int(st.st_mtime) & 0xFFFFFFFF, st.st_size) + b"code"
    finally:
        made.unlink(missing_ok=True)


def starter(asked, name: str, version: str):
    """The three small files of a made-up package, and its programs."""
    raw = {"package.json": json.dumps({"name": name.rpartition("node_modules/")[2], "version": version}).encode(), "index.js": b"module.exports = 1\n",
        "README.md": ("# " + name).encode()}
    return {**raw, **dict.fromkeys(asked.get("bin", {}).get(name, {}).values(), b"#!/usr/bin/env node\n")}


def archived(files) -> bytes:
    """A package the way the registry sends it."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, raw in files.items():
            item = tarfile.TarInfo("package/" + name)
            item.size = len(raw)
            tar.addfile(item, io.BytesIO(raw))
    return out.getvalue()


def kept(archive: bytes) -> Path:
    """Where npm keeps an archive, in the made-up cache that npm_config_cache has to name. Never in the one of this computer."""
    name = hashlib.sha512(archive).hexdigest()
    return Path(os.environ["npm_config_cache"]) / "_cacache/content-v2/sha512" / name[:2] / name[2:4] / name[4:]


def keep(archive: bytes) -> str:
    p = kept(archive)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(archive)
    return "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode()


def install(case, packed, root: Path, put) -> None:
    """What npm leaves beside the packages: its cache, the links to programs, its own list, and package.json with its lock file outside."""
    asked = case["npm"]
    years = asked.get("years", 1)
    listed = {"node_modules/" + n: dict({"version": v}, **({"bin": dict(asked["bin"][n])} if n in asked.get("bin", {}) else {})) for n,
        v in asked["packages"].items()}
    app = {**asked_for(listed), **asked.get("app", {})}
    for n, v in asked["packages"].items():
        package, says = listed["node_modules/" + n], asked.get("says", {}).get(n, {})
        package.update({k: x for k, x in says.items() if k != "scripts"})
        if packed[n]["package.json"] == starter(asked, n, v)["package.json"]:      # it says of itself what the lists say of it
            packed[n]["package.json"] = json.dumps({**json.loads(packed[n]["package.json"]), **{k: x for k, x in {**package,
                **says}.items() if k not in FROM_NPM}}).encode()
            if not any(f["path"] == n + "/package.json" for f in case["files"]):
                put(root / n / "package.json", packed[n]["package.json"], years)
        archive = archived(packed[n])
        package.update(resolved=address(n, v), integrity=keep(archive))
        cached = kept(archive)
        state = asked.get("cache", {}).get(n)
        if state == "gone":
            cached.unlink()
        elif state == "damaged":
            cached.write_bytes(archive[:-1] + bytes([archive[-1] ^ 1]))
        for link, target in asked.get("bin", {}).get(n, {}).items():
            (root / ".bin").mkdir(exist_ok=True)
            os.symlink("../%s/%s" % (n, target), root / ".bin" / link)
            (root / n / target).chmod(0o755)
        package.update(asked.get("changed", {}).get(n, {}))
    outside = {k: dict(v, version=asked.get("lock_says", {}).get(k[13:], v["version"])) for k, v in listed.items()
               if k[13:] not in asked.get("not_in_lock", [])}
    put(root / ".package-lock.json", in_npms_way({**LISTS, "packages": listed}), years)
    for name, raw in (("package.json", app), ("package-lock.json", {**LISTS, "packages": {"": app, **outside}})):
        if name not in asked.get("without", []):
            put(root.parent / name, in_npms_way(raw), years)


LISTS = {"name": "app", "version": "1.0.0", "lockfileVersion": 3, "requires": True}


FROM_NPM = {"dev", "peer", "optional", "devOptional", "hasInstallScript"}       # npm writes these into its lists, no package says them


def in_npms_way(raw) -> bytes:
    try:
        return lock.written(lock.as_npm_writes(raw)).encode()
    except ValueError:      # a name no package can have
        return lock.written(raw).encode()


def address(place: str, version: str) -> str:
    name = place.rpartition("node_modules/")[2]
    return "%s%s/-/%s-%s.tgz" % (lock.REGISTRY, name, name.rpartition("/")[2], version)


def has_npm() -> bool:
    """Whether an npm that Ariadne knows is here."""
    return bool(npm._this_npm(lambda path: None))


def surroundings(temp: Path) -> None:
    """The npm of this computer with a cache and settings of its own. Nothing of the person here.
    Where there is no npm that Ariadne knows, a stand-in is looked at: no trial can be made with it, so nothing is said of node_modules."""
    if not has_npm():
        home = temp / "tools/lib/node_modules/npm"
        (home / "bin").mkdir(parents=True)
        (temp / "tools/bin").mkdir()
        (home / "package.json").write_text('{"name": "npm", "version": "10.9.9"}')
        for file in (home / "bin/npm-cli.js", temp / "tools/bin/node"):
            file.touch(0o755)
        os.symlink(home / "bin/npm-cli.js", temp / "tools/bin/npm")
        os.environ["PATH"] = "%s:%s" % (temp / "tools/bin", os.environ["PATH"])
    for name in [n for n in os.environ if n.startswith(("npm_config_", "NODE_")) or n in ("PREFIX", "DESTDIR", "SOURCE_DATE_EPOCH")]:
        del os.environ[name]
    os.environ.update(npm_config_cache=str(temp / "npm"), npm_config_userconfig=str(temp / "npmrc"))


def asked_for(listed):
    """Writes into the list which package needs which, going by where they lie, and gives the package.json for the ones on top."""
    app = {"name": "app", "version": "1.0.0", "dependencies": {}}
    for place, package in listed.items():
        above, _, name = place.rpartition("node_modules/")
        (listed.get(above.rstrip("/"), {}) if above else app).setdefault("dependencies", {})[name] = package.get("version", "")
    return app


class Old(zipfile.ZipInfo):
    """A name in the letters of DOS, without the mark for UTF-8."""

    def _encodeFilenameFlags(self):
        return self.filename.encode("cp437"), self.flag_bits & ~0x800


def pack(b, root: Path, base: Path) -> None:
    with zipfile.ZipFile(base / b["path"], "w") as z:
        for p in sorted(q for q in root.rglob("*") if q.is_file()):
            rel = str(p.relative_to(root))
            if rel not in b["zip"].get("leave_out", []):
                raw = p.read_bytes()
                info = (Old if b["zip"].get("old_names") else zipfile.ZipInfo)(root.name + "/" + rel, (2026, 1, 1, 0, 0, 0))
                info.external_attr = p.stat().st_mode << 16
                z.writestr(info, raw[:-1] + b"?" if rel in b["zip"].get("other_content", []) else raw)


def extra(root: Path, base: Path, e) -> None:
    do, p = e["do"], root / e["path"]
    p.parent.mkdir(parents=True, exist_ok=True)
    if do == "empty":
        p.mkdir(parents=True, exist_ok=True)
    elif do == "link":
        os.symlink(e["to"], p)
    elif do == "hardlink":
        os.link(root / e["to"], p)
    elif do == "hardlink_outside":
        os.link(p, base / "second name")
    elif do == "fifo":
        os.mkfifo(p)
    elif do == "sticky":
        os.chmod(p, 0o1755)
    elif do == "nfd_name":
        p = root / unicodedata.normalize("NFD", e["path"])
        p.write_text("x")
    elif do == "mode":
        os.chmod(p, int(e["to"], 8))
    elif meta.MAC and do in ("hidden", "locked"):
        os.lchflags(p, 0x8000 if do == "hidden" else 0x2)
    elif meta.MAC and do == "acl":
        meta._set_acl(str(p), b"!#acl 1\ngroup:ABCDEFAB-CDEF-ABCD-EFAB-CDEF0000000C:everyone:12:deny:delete\n")
    elif meta.MAC:
        name, value = {"comment": ("com.apple.metadata:kMDItemFinderComment", plistlib.dumps("mine", fmt=plistlib.FMT_BINARY)),
                       "attribute": ("com.example.mine", b"mine"),
                       "tag": ("com.apple.metadata:_kMDItemUserTags", b"bplist00\xa1\x01VRed\n6"),
                       "quarantine": (appledouble.QUARANTINE, b"0083;65000000;Safari;"),
                       "fork": (appledouble.RESOURCE_FORK, b"fork" * 500)}[do]
        meta._set_xattr(str(p), name, value)


def full_state(root: Path):
    """Everything a check could have changed, last-opened times left out."""
    seen = scan_tree(root, refused=[])
    return {k: seen[k] for k in archive.KINDS}, tree_state(root)


def one(case, temp: Path, damages: int):
    out = {"id": case["id"], "problems": []}
    base, place = temp / case["id"], temp / (case["id"] + "-place")
    base.mkdir()
    place.mkdir()
    root = build(case, base)
    before = full_state(root)
    out["again"], out["replaceable"] = facts.describe(root)["again"], replaceable(case["expect"])
    if not meta.MAC and any(e["do"] in MAC_ONLY for e in case.get("extras", [])):
        out["replaceable"] = bool(out["again"])     # there is no place for these marks here, so the folder is another one than the writer meant
    below = {d["path"] for d in facts.describe(base, [facts.MOST_READ])["deeper"]}
    if (case["name"] in below) != bool(out["again"]) or any(d.startswith(case["name"] + "/") for d in below) and out["again"]:
        out["problems"].append("the list of the folder above says something else")
    want = {CODES[c] for c in case["expect"]["refused"] if c in CODES}
    got = {r["code"] for r in check.look(root)["refused"]}
    if not meta.MAC and "case_collision" in got:
        want.add("case_collision")      # here both names became files, on a Mac only one
    out["refused_right"] = want == got
    try:
        done = check.make_backup(root, place)
        out["backed_up"] = True
        rng, raw = random.Random(case["id"] + "damage"), Path(done["backup"]).read_bytes()
        out["damaged"] = out["accepted"] = 0
        for _ in range(damages):
            bad = bytearray(raw)
            bad[rng.randrange(len(raw))] ^= 1 << rng.randrange(8)
            (temp / "bad.zip").write_bytes(bad)
            try:
                bring.test_again(temp / "bad.zip", temp)
                out["accepted"] += 1        # whatever the change did
            except AriadneError:
                pass
            out["damaged"] += 1
    except AriadneError as exc:
        out["backed_up"], out["stopped"] = False, exc.code
        if list(place.iterdir()):
            out["problems"].append("a file was left behind")
    if out["backed_up"] == bool(want):
        out["problems"].append("backed up although it had to be refused" if want else "not backed up: " + out["stopped"])
    if full_state(root) != before:
        out["problems"].append("the folder changed")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="+", help="files with cases; files with results are passed over")
    ap.add_argument("--damages", type=int, default=2, help="damaged backups tried per folder")
    ap.add_argument("--strict", action="store_true", help="fail on any change, unnamed loss, accepted damage or wrong \"can come back\"")
    ap.add_argument("--out", help="write the result as JSON")
    args = ap.parse_args()
    rows = []
    for file in args.cases:
        if Path(file).name.startswith("result"):
            continue
        temp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ariadne-bench-")))
        surroundings(temp)
        try:
            for case in json.loads(Path(file).read_text(encoding="utf-8")):
                rows.append(dict(one(case, temp, args.damages), set=Path(file).stem, name=case["name"]))
        finally:
            meta.unlock(temp)
            shutil.rmtree(temp)
    result = {
        "folders": len(rows),
        "folders_changed": sum("the folder changed" in r["problems"] for r in rows),
        "losses_not_named": sum(not r["refused_right"] or bool(r["problems"]) for r in rows),
        "damaged_backups_tried": sum(r.get("damaged", 0) for r in rows),
        "damaged_backups_accepted": sum(r.get("accepted", 0) for r in rows),
        "wrongly_said_to_come_back": sum(bool(r["again"]) and not r["replaceable"] for r in rows),
        "replaceable": sum(r["replaceable"] for r in rows),
        "replaceable_and_proven": sum(bool(r["again"]) and r["replaceable"] for r in rows)}
    print(json.dumps(result, indent=1))
    for r in rows:
        if r["again"] and not r["replaceable"] or not r["refused_right"] or r["problems"]:
            print(r["set"], r["id"], r["name"], r["again"], r["problems"])
    if args.out:
        Path(args.out).write_text(json.dumps(dict(result, rows=rows), indent=1) + "\n")
    bad = result["folders_changed"] + result["losses_not_named"] + result["damaged_backups_accepted"] \
        + result["wrongly_said_to_come_back"]
    return 1 if args.strict and bad else 0


if __name__ == "__main__":
    sys.exit(main())
