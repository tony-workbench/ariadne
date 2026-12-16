# Changelog

All notable changes to this project are written here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- Requests turn thinking off: a thinking model spent all 40 tokens thinking and returned no answer.
- An empty Novita account (403 NOT_ENOUGH_BALANCE) now stops the agent with "no credit left" instead of "the model service refused the key".
- Receipts and manifests are read and written only under receipts/ for run ids Ariadne made (Snyk path traversal).
- The stage and the shop send messages only to each other's exact origin and ignore any other sender (Snyk postMessage).
- The stage fits a 1440 x 813 window as well as 1440 x 900; the disk bar is never pushed off the screen.
- Labels in the disk bar carry their unit and shorten instead of being cut; the space-short box hides when space is no longer short.
- Changed letters get one red box per run of letters that never covers the labels.
- The preview picture shows in recorded frames.
- After an offline restore the badge reads "Offline restore" and the screen says 0 outside connections.
- Tests pass on a case-insensitive Mac disk.
- The page load check on the still and replay pages reads only drawn text, so the pages' own script source no longer makes them count as not loaded; the cloud dry run now runs that check.

### Added

- Real Snyk Code scans of `ariadne/` and `site/` (`evidence/snyk/`): 12 medium before, 5 after; every open finding has its reason.
- A real Entire checkpoint of the Claude Code session that adds the refusal rule (`evidence/entire/`, `demo/entire_record.py`); it replaces the simulated one.
- `demo/novita_live.py` runs the agent rounds against the real Novita API, compares each choice with the rules and counts unsafe choices; `evidence/novita-live.json` holds 25 real runs.
- The model is told what each tool does and what its results mean, so it compares the remote copy before proving an archive.
- Online demo with nothing to install: the stage steps through the screens recorded from a real run, plus the replay, still and comparison pages (`demo/build_pages.py`, published to GitHub Pages on every push).
- `START_HERE.md` with 1, 5 and 15-minute routes, a table from each thing to check to its command or test, and the required items.
- `./verify.sh` step 5 checks every README number against the evidence file it names, every local link, and that no tracked file holds a key or a home path; it ends with `ALL CHECKS PASSED (5)`.
- A workflow runs the README commands as written on Python 3.9 and 3.13.
- MIT licence (LICENSE), the owner's choice.
- The still, replay and comparison pages are measured at 900 px in Chrome and in the cloud (`tests/page_layout_check.py`); the comparison page now fits one screen and the replay numbers fit the first screen.
- README first screen with three screens of a run and a replay button.
- `tests/layout_check.py`, an APFS-like disk and fault canaries in the Mac dry run; `verify.sh` runs every step and prints a summary.

## [0.1.0] - 2026-12-13

### Added

- Stage page for a 1440 x 900 projector: one shop, one sign, one disk bar and one main button per screen.
- Help me make room: the agent compares with the cached remote copy, refuses it when the word is missing, then proves a local archive by unpacking it into an empty folder and checking every file.
- One-time approval bound to the run, the manifest, the archive and the task, valid for 300 s; changing the sign voids it.
- Removal by a fixed executor through staging, preview render with its temporary frames released, and offline restore into a new folder on a new address.
- 30-second version (no render) and 3-minute version (a damaged archive refused on purpose), both switched from Tools on the stage.
- Three agent modes: simulated model (default, no key), rules mode, and the Novita online agent with `NOVITA_API_KEY` and `NOVITA_MODEL`.
- Recorded replay with a verify command that recomputes every number.
- `rehearse`, `preflight`, `reset`, `start`, `export`, `verify` and `counterexample` commands.
- Comparison experiment (`demo/compare.py`) and its page `/compare`.
- Five-second still page `/still` and the replay page `/replay`.
- The preview is made from a local video clip; a missing or damaged clip stops the render and keeps Restore available.
- Blind test kit with a simulated pre-test, and the plugin check list in `docs/`.
- `verify.sh` and `run_on_mac.sh` for full checks, and the 1440 x 900 screenshot check with Chrome.

### Security

- The model address must be the Novita endpoint or a loopback stand-in; the shop launch check accepts loopback only.
- Links, special files, extended attributes, nested mounts and unregistered folders are refused before anything is archived.
