"""Build the online demo: the stage stepping through screens recorded from a real run, plus
the replay, still and comparison pages, as plain static files (no server, no key).

    python3 demo/build_pages.py --out _site

The pages are the same files the local stage serves; only their absolute paths are made
relative and the replay data is checked here once and written next to them.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ariadne import replay  # noqa: E402

SITE = ROOT / "site"
SAMPLE = "replay-sample.json"

# (file, [(old, new), ...]); every pair must match, so a change in a page fails the build
REWRITES = {
    "stage.html": [
        ('href="/site/stage.css"', 'href="site/stage.css"'),
        ('href="/site/phone.css"', 'href="site/phone.css"'),
        ('href="/still"', 'href="still.html"'),
        ('href="/replay"', 'href="replay.html"'),
        ('href="/compare"', 'href="compare.html"'),
        ('<script src="/site/frames.js"></script>',
         '<script>if (!new URLSearchParams(location.search).get("fixture")) '
         '{ history.replaceState(null, "", "?fixture=start"); }</script>\n'
         '<script src="site/frames.js"></script>'),
        ('<script src="/site/stage.js"></script>',
         '<script src="site/stage.js"></script>\n<script src="site/tour.js"></script>'),
    ],
    "still.html": [
        ('href="/site/stage.css"', 'href="site/stage.css"'),
        ('href="/site/phone.css"', 'href="site/phone.css"'),
        ("fetch('/api/replay' + (src ? '?src=' + encodeURIComponent(src) : ''), {cache: 'no-store'})",
         "fetch('site/api-replay.json', {cache: 'no-store'})"),
        ('src="/site/page-measure.js"', 'src="site/page-measure.js"'),
    ],
    "replay.html": [
        ('href="/site/stage.css"', 'href="site/stage.css"'),
        ('href="/site/phone.css"', 'href="site/phone.css"'),
        ("fetch('/api/replay' + (src ? '?src=' + encodeURIComponent(src) : ''), {cache: 'no-store'})",
         "fetch('site/api-replay.json', {cache: 'no-store'})"),
        ('src="/site/page-measure.js"', 'src="site/page-measure.js"'),
    ],
    "compare.html": [
        ('href="/site/stage.css"', 'href="site/stage.css"'),
        ('href="/site/phone.css"', 'href="site/phone.css"'),
        ("fetch('/site/compare.json')", "fetch('site/compare.json')"),
        ('src="/site/page-measure.js"', 'src="site/page-measure.js"'),
    ],
    "stage.js": [("fetch('/site/fixtures/'", "fetch('site/fixtures/'")],
    "frames.js": [("(FIXTURE ? '/site/fixtures/' : '/preview/')", "(FIXTURE ? 'site/fixtures/' : '/preview/')")],
}
PAGES = {"stage.html": "index.html", "still.html": "still.html",
         "replay.html": "replay.html", "compare.html": "compare.html"}
ASSETS = ["stage.css", "phone.css", "frames.js", "stage.js", "tour.js", "page-measure.js", "compare.json"]


def rewrite(name: str) -> str:
    text = (SITE / name).read_text(encoding="utf-8")
    for old, new in REWRITES.get(name, []):
        if text.count(old) != 1:
            raise SystemExit("build_pages: %s no longer contains %r once" % (name, old))
        text = text.replace(old, new)
    return text


def replay_response() -> dict:
    """What the stage server answers for /api/replay?src=replay-sample.json."""
    data = json.loads((SITE / SAMPLE).read_text(encoding="utf-8"))
    check = replay.verify(data)
    if not check.get("ok"):
        raise SystemExit("build_pages: the sample recording does not verify")
    return {"label": data.get("label"), "note": data.get("note"), "summary": data.get("summary"),
            "check": check, "events": data.get("events") or []}


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    (out / "site" / "fixtures").mkdir(parents=True)
    for src, dst in PAGES.items():
        (out / dst).write_text(rewrite(src), encoding="utf-8")
    for name in ASSETS:
        (out / "site" / name).write_text(rewrite(name), encoding="utf-8")
    for f in sorted((SITE / "fixtures").iterdir()):
        if f.suffix in (".json", ".png"):
            shutil.copyfile(f, out / "site" / "fixtures" / f.name)
    (out / "site" / "api-replay.json").write_text(json.dumps(replay_response()), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="_site")
    out = build(Path(ap.parse_args().out).resolve())
    print("built %s (%d files)" % (out, sum(1 for p in out.rglob("*") if p.is_file())))


if __name__ == "__main__":
    main()
