# Ariadne

**Ariadne makes room on your laptop by proving it can bring your work back, including the edit you never pushed.**

| Saved locally just now | Remote copy ("GitHub") refused | Restored offline |
|---|---|---|
| ![Local shop sign reads KIWI 7](docs/img/local.png) | ![KIWI 7 next to the remote copy's OPEN, crossed out](docs/img/remote.png) | ![The restored shop sign reads KIWI 7](docs/img/restored.png) |
| **KIWI 7** | OPEN: missing the latest change | **KIWI 7**, 10 of 10 files match |

**155.4 MiB freed, and the word that was never pushed came back.** Net saving of a 320 MiB sample workspace quota in the recorded run (`evidence/replay.json`, cloud, simulated model); the screens above are Chrome on a Mac (`docs/img/SOURCE.txt`).

[Try it online, nothing to install](https://tony-workbench.github.io/ariadne/) · [Start here: 1, 5 or 15 minutes](START_HERE.md) · [![Replay this run](docs/img/replay-button.svg)](#replay-it)

Scope: only the demo workspace Ariadne generates; plain files, relative paths and bytes. The archive stays on this laptop.

Uses **Novita** (its model picks one of four tools each step: 25 real runs, 0 unsafe choices, the project kept 25 of 25 times: `evidence/novita-live.json`), **Entire** (records the Claude Code session that added the refusal rule and ties it to its commit: `evidence/entire/`) and **Snyk** (Snyk Code scans what ships, `ariadne/` and `site/`: 12 medium before, 5 after, all 5 reviewed: `evidence/snyk/summary.json`).

---

## Why

A render needs 96 MiB and the disk has 80 MiB free. A cleaner would delete the project folder, and the GitHub copy is a commit behind: it still says OPEN, not the KIWI 7 typed a minute ago.
Ariadne archives the folder, unpacks the archive into an empty folder to prove every file comes back, and only then frees the space. One press restores it, with the network off.

## Try it

Requirements: Python 3.9 or newer, any web browser. No account, no API key, no network, nothing to install.

```bash
python3 -m ariadne rehearse      # fresh demo workspace, then checks disk, port, data and archives
python3 -m ariadne start --open  # stage at http://127.0.0.1:8765/
```

Then press the one big button on each screen: type a word on the shop sign and save, **Help me make room**, **Remove original folder, keep archive**, **Restore offline**. The word comes back. `START_HERE.md` explains the three agent modes; `docs/script.md` has the 30-second, 60-second and 3-minute scripts.

## Replay it

The replay page redraws a recorded run from its hash-chained event log and shows "Not verified" for anything it cannot recompute. Online: [replay](https://tony-workbench.github.io/ariadne/replay.html), [five-second still](https://tony-workbench.github.io/ariadne/still.html), [comparison](https://tony-workbench.github.io/ariadne/compare.html). Locally: start the stage with `python3 -m ariadne start`, then open `http://127.0.0.1:8765/replay?src=replay-sample.json`; `/still?src=replay-sample.json` is the five-second still of the same run. `python3 -m ariadne verify evidence/replay.json` recomputes every number on the command line.

## How it works

```mermaid
flowchart LR
  A[Out of space] --> B{Agent: model in Novita format<br/>picks one of 4 tools}
  B -->|remote copy differs| C[Refuse the remote copy]
  B --> D[Archive, unpack in an empty folder,<br/>check every SHA-256]
  D --> E[Person approves one removal]
  E --> F[Fixed executor removes the folder]
  F --> G[Restore offline: KIWI 7 is back]
  D -. receipt .-> H[(Hash-chained event log)]
  N[Entire checkpoint:<br/>the session that wrote the refusal rule] -.-> E
  S[Snyk Code scan of ariadne/ and site/] -.-> D
```

1. **Out of space.** A preview needs 96 MiB of render cache; the demo workspace has 80 MiB free (short by 16).
2. **Remote refused.** The agent compares the project with the cached remote copy. The sign differs (1 changed file), so trusting GitHub would lose the edit.
3. **Trial restore.** The project is zipped, unpacked into an empty folder, every file's SHA-256 is checked against the manifest, and the shop is started from that folder to read the sign. The receipt is saved before anything else.
4. **Approval.** The person approves one removal. The approval is bound to this run, this manifest, this archive and this task, and expires after 300 s. Changing the sign afterwards voids it.
5. **Removal.** A fixed executor (not the model) pauses writes, checks the folder is still the same one, moves it to staging, checks again, then removes it. The preview renders and its temporary frames are released.
6. **Offline restore.** One press unpacks the local archive into an empty folder, checks every file, moves it into place without overwriting anything, and starts the shop on a new address.

The agent can choose only among four tools (`compare_base`, `prove_archive`, `keep`, `ask_user`), makes at most three decisions of 3 s each, and sees only a category, a temporary id, a size and the tools: never file names, paths, content or the word. Every step is written to a hash-chained event log; the replay recomputes every number from it and shows "Not verified" for anything missing.

## Measured results

| Check | Result | Evidence |
|---|---|---|
| Full 60-second flow over HTTP, random words | 50 of 50 rounds passed (about 5.7 s per round, slowest 6.4 s) | `evidence/e2e-50-rounds.json` |
| Safe-return chain (word, refusal, trial restore, removal, offline reopen with no network, byte check, replay) | 11 of 11 steps passed | `./verify.sh` step 1 |
| Fault table from the plan (links, decoys, damaged archive, killed writer, interrupted staging, no space, same-name folder, bad model output, tampered replay) | all pass | `tests/test_faults.py` |
| Files opened in protected folders during a scan | 0 | `evidence/privacy.json` |
| Code word, record marker or folder name found in model requests | none | `evidence/privacy.json` |
| Comparison, same snapshot, 3 runs each | delete only brings back 0 of 10 files; the remote copy brings back 2 of 10 with the sign OPEN; Ariadne brings back 10 of 10 with the word in 3 of 3, estimate 155.4 MiB = measured 155.4 MiB | `evidence/compare.json`, `/compare` |
| Novita agent (`qwen/qwen3.8-flash`), the plan's 5 rounds, 5 runs each | 0 unsafe choices in 73 decisions; the same step as the rules in 63, a more cautious step in the other 10 (prove first, or keep); project kept 25 of 25; about 1.1 s per decision | `evidence/novita-live.json` |
| Snyk Code scan of `ariadne/` and `site/` | 12 medium before, 5 after; the 5 are reviewed (values escaped in another file) | `evidence/snyk/summary.json` |

Real runs: the Novita agent rounds, the Snyk Code scans and the Entire checkpoint. Without a key the stage uses a local stand-in in the Novita format, labelled "Simulated model" wherever it appears.

## Development

```bash
./verify.sh                                     # everything, about 5 min, ends with ALL CHECKS PASSED (5)
PYTHONPATH=. python3 -m unittest tests.test_faults tests.test_agent tests.test_scan
ARIADNE_E2E_ROUNDS=50 PYTHONPATH=. python3 -m unittest tests.test_e2e
python3 demo/record_fixtures.py                 # re-record screen fixtures from real runs
python3 demo/evidence.py                        # re-make the evidence files
python3 demo/compare.py                         # comparison experiment (p.8), writes evidence/compare.json
python3 demo/screens.py --out shots             # 1440 x 900 screenshots with Chrome, checked against the size rules
python3 demo/build_pages.py --out _site         # the online demo as static files (published to GitHub Pages on every push)
python3 demo/novita_live.py                     # agent rounds against the real Novita API (needs NOVITA_API_KEY)
python3 demo/entire_record.py                   # record a real Entire checkpoint in a throwaway repo (needs entire, claude)
snyk code test .                                # Snyk Code on ariadne/ and site/ (.snyk excludes demo/ and tests/)
./run_on_mac.sh                                 # preflight, verify.sh and screenshots on a Mac
```

Tech stack: Python standard library (3.9+), plain HTML, CSS and JavaScript, no dependencies. Layout: `ariadne/` the tool, `demo/` generators and scripts, `site/` stage and replay pages, `tests/`, `evidence/`, `docs/`.

`python3 -m ariadne --base PATH <command>` puts the demo workspace elsewhere (default `./demo-workspace`). Environment variables: `NOVITA_API_KEY` and `NOVITA_MODEL`, for example `qwen/qwen3.8-flash` (online agent), `ARIADNE_SIM_MODE` (`ok`, `invalid_tool`, `raw_path`, `timeout`, `no_credit`, `malformed`) to make the stand-in misbehave, `ARIADNE_FAKE_DISK_FREE_MIB` to rehearse a restore with too little space.

## Limits

- It works only on the demo workspace it generates and never scans a home folder.
- Version 1 promises relative paths and the bytes of plain files. Permissions, extended attributes, empty folders, git history, links and special files are not promised; a project with them is refused.
- The archive is on the same laptop: no protection against disk failure.
- Disk numbers are a demo quota counted from file sizes, not the Mac's free space.
- A media-heavy project does not compress; Ariadne says "Not enough saved this time." and keeps it (`python3 -m ariadne counterexample`).

More: `docs/verification.md` (every plan item and its result), `docs/decisions.md`, `docs/checklist.md`, `CHANGELOG.md`.

## Contributing

Open an issue before a larger change, run `./verify.sh` before a pull request, and keep every on-screen text in English.

## License

MIT. See [LICENSE](LICENSE).

Last reviewed: 2026-12-13.
