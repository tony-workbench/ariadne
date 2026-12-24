# Working on Ariadne

- The chosen folder is only ever read. A new folder is made only where a person asks for one, and never over anything. A new call that can write, delete or start a program has to be added to `MAY_WRITE` in `tests/test_check.py` on purpose.
- Python 3.9 and its standard library only; the pages are plain HTML, CSS and JavaScript. Nothing is loaded from elsewhere.
- "Can come back" is said only when every single file is accounted for. Never add a guess; see `docs/decisions.md`.
- A backup is called one only after its trial restore. Refuse what could not be given back, with the reason.
- Nothing says or implies that a folder is backed up unless folder and backup were compared for that very showing.
- Tests make their own folders in temporary places. Do not run anything on a folder of your own.
- Every fixed bug gets a test that failed before. Then run `./verify.sh`, `ruff check .` and `pyright`.
- Browsers in tests run without a window and in a context of their own.
- Everything in the repository is in plain English. Numbers in the README come from `bench/result.json`.
- A release: set the version in `ariadne/__init__.py`, give it a dated part in `CHANGELOG.md`, and tag that commit `vX.Y.Z`. `tests/test_docs.py` compares them.
