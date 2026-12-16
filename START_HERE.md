# Start here

## 1 minute

Open the [online demo](https://tony-workbench.github.io/ariadne/) (nothing to install). Press the big button on each screen: the sign says KIWI 7, GitHub's copy still says OPEN and is refused, the archive is proven, the folder is removed, and KIWI 7 comes back offline. The last step links to the [recorded run's numbers](https://tony-workbench.github.io/ariadne/replay.html).

## 5 minutes

You need Python 3.9 or newer and a web browser. No account, no API key, no install step, no network.

| Step | Command or link | You should see |
|---|---|---|
| Fresh demo | `python3 -m ariadne rehearse` | `PASS` for disk, port, data and archives (about 7 s) |
| Run it yourself | `python3 -m ariadne start --open` | The stage at `http://127.0.0.1:8765/`; type a word, then **Help me make room**, **Remove original folder, keep archive**, **Restore offline**: your word comes back |
| Recompute a recorded run | `python3 -m ariadne verify evidence/replay.json` | Every number recomputed from the hash-chained log, exit 0 |
| Damage the archive | Tools, then **Damage the next archive**, then **Help me make room** | "The trial restore failed." "Original kept. There is no remove button." |
| Check everything | `./verify.sh` | `ALL CHECKS PASSED (5)` after about 5 min |

`rehearse` again goes back to the start state. Port busy: `python3 -m ariadne start --port 8766 --open`. `docs/script.md` has the spoken lines for 30 s, 60 s and 3 min.

## 15 minutes

Read `ariadne/flow.py` (about 660 lines): `_prove` unpacks the archive into an empty folder and checks every SHA-256 before anything may be removed, `create_consent` binds one approval to this run, manifest, archive and task for 300 s, and `_execute` re-checks the folder before and after moving it to staging. Then `ariadne/agent.py` (about 260 lines): the model may only pick one of four tools and never sees a file name, path, content or the word.

## What to check

| What | Where to see it | Command or test |
|---|---|---|
| The agent chooses its own tools toward a goal | Stage: "Agent" label and its steps; refusing the remote copy, proving the archive | `python3 -m unittest tests.test_agent` (`test_local_edit_refuses_remote_and_proves`, `test_at_most_three_decisions`) |
| Nothing is deleted without proof and a person's yes | Verified and removed screens; receipt | `python3 -m unittest tests.test_faults` (`test_truncated_archive`, `test_old_approval_refused_then_second_word_restored`, `test_expired`, `test_used_once`) |
| The model sees no names, paths or content | `evidence/privacy.json` | `tests.test_agent` `test_privacy` |
| It really works, end to end | Online demo; replay page | `./verify.sh` steps 1 and 4; `evidence/e2e-50-rounds.json` (50 of 50) |
| Better than the obvious ways | [Comparison page](https://tony-workbench.github.io/ariadne/compare.html) | `python3 -m unittest tests.test_compare` |
| Novita | `evidence/novita-live.json` | `python3 demo/novita_live.py`: 25 real runs, 0 unsafe choices, project kept 25 of 25; the stage uses Novita when `NOVITA_API_KEY` and `NOVITA_MODEL` are set |
| Entire | `evidence/entire/` (checkpoint, transcript, commit) | `python3 demo/entire_record.py` records it again |
| Snyk | `evidence/snyk/summary.json` | `snyk code test .`: 12 medium before, 5 after, all 5 reviewed |
| Every number is measured | README "Measured results" | `./verify.sh` step 5 (`tests/test_readme.py`) |

## What is in the repository

| Item | Where |
|---|---|
| Code | `ariadne/`, MIT licence (`LICENSE`) |
| Working demo | [online demo](https://tony-workbench.github.io/ariadne/); `python3 -m ariadne start --open` |
| How to run it | `README.md`, this file |
| Demo script | `docs/script.md` |
| Proof of results | `evidence/`, `./verify.sh` |

## Three ways to run the agent

The stage always shows which one is in use, next to the agent's steps.

| Mode | How to choose it | What it is |
|------|------------------|------------|
| Simulated model (default) | nothing to set | A local stand-in that speaks the Novita chat format and makes the same choices the rules would. Labelled "Simulated model (local stand-in, no API key)". |
| Rules mode | `python3 -m ariadne start --backend rules` | No model at all. Fixed rules pick the tools. Labelled "Rules mode (no model)". |
| Online agent | set `NOVITA_API_KEY` and `NOVITA_MODEL`, then `start` | Novita's chat endpoint picks the tools. It sees only a category, a temporary id, a size and what each tool can do: no file names, paths, content or the word. If it times out, runs out of credit or answers badly, the agent stops and says why. |

## Recorded runs

- `python3 -m ariadne export` writes the event log of the last run to `evidence/replay.json`.
- `python3 -m ariadne verify evidence/replay.json` recomputes every number in it and exits non-zero if anything was changed or is missing.
- With the stage running, `http://127.0.0.1:8765/replay?src=replay-sample.json` shows the recorded sample run, checked again when the page opens, and `/still?src=replay-sample.json` shows its five-second still. `/replay` and `/still` without `src` show the run you just did. Everything there is labelled "Recorded".
- `/compare` shows the comparison experiment: the same snapshot made room for in three ways, and which way brings the word back.

## More rounds

`ARIADNE_E2E_ROUNDS=50 ./verify.sh` runs the full 60-second flow 50 times.

## What is in the folder

| Folder | What |
|--------|------|
| `ariadne/` | The tool: scan, archive and trial restore, approval, removal, offline restore, agent, stage server, replay. |
| `demo/` | Synthetic workspace generator, the local model stand-in, scripts that record fixtures and evidence, screenshot script. |
| `site/` | The stage page, the replay page and the recorded screen fixtures. |
| `tests/` | Unit, fault, end-to-end and screen tests. |
| `evidence/` | Measured results (50-round run, replay, privacy check, agent rounds, real Novita runs, Snyk scans, the Entire checkpoint). |
| `docs/` | Checklist from the plan, verification results, decisions, script, blind test kit (`blind-test.md`), plugin check. |

## Limits

- Works only on the demo workspace it generates. It never scans a home folder.
- Version 1 restores relative paths and the bytes of plain files. Permissions, extended attributes, empty folders, git history and links are not promised; a project that has them is refused.
- The archive stays on this laptop. It does not protect against disk failure.
- The disk numbers are a demo quota of 320 MiB counted from file sizes. They are not the Mac's free space.
