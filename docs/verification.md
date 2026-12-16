# Verification

Every id from `docs/checklist.md`, the result and where the evidence is. "Met" means checked by a test or a recorded run that anyone can repeat with the command named. Items that are not fully met say so and say what is missing.

Last full check: 2026-12-13. Cloud: Python 3.13 and 3.9.25, Linux, simulated model. Mac: the run script (`run_on_mac.sh`) on the stage Mac with Google Chrome, simulated model, on commit 17853e5 (run2): all steps passed. Run3 (check-only, commit c568495): verify.sh 4 of 4, 23 frames at 900 and 813 passed, comparison page passed; still and replay pages failed only on a fault in the load check itself. Run4 (check-only, commit c2ef999): all steps passed, exit 0.

## Summary

| | Count |
|---|---|
| Met (P5.6 with measured numbers in place of the plan's worked example) | 99 |
| Event-day items: ready, done on the day as the plan schedules them | 2 (P10.1, P11.1) |
| Built, the last step is the owner's (the submission form) | 1 (P10.3) |

Nothing in the plan was dropped. The three items outside "Met" are all built; what they still need is something this build cannot get on its own: five people on the day, or the owner filling in the submission form.

## Extras beyond the plan

- 30-second version as a switch in the Tools drawer, with its own end-to-end test.
- Five-second still page (`/still`) and replay page (`/replay`) that check a recording on the server before showing it.
- Comparison page (`/compare`) drawn from the comparison experiment.
- Simulated blind pre-test with five AI readers before the real one (`docs/blind-test.md`); three wording fixes came out of it.
- Damaged video clip, damaged archive, model timeout and Chrome crash are all tested; the restore still works when the preview cannot render.
- Hash-chained event log, so a removed or edited event is caught by the replay check.
- Python 3.9 and 3.15 support, checked with the whole run script in a Mac dry run.

## Results

| Id | Result | Evidence |
|----|--------|----------|
| P1.1 | Met. Offline shop page, word saved to `sign.json`, cached remote copy says OPEN. | `tests/test_e2e.py`, `demo/verify_chain.py` step 2 |
| P1.2 | Met. 16 MiB short at the start; after removal the 96 MiB render fits. | `evidence/replay.json` (removed, render_done) |
| P1.3 | Met. compare_base reports a mismatch (1 changed file); remote route refused. | `tests/test_e2e.py`, `tests/test_agent.py` |
| P1.4 | Met. Zip, unpack into an empty folder, every SHA-256 checked, shop started from the trial folder. | `tests/test_faults.py`, `demo/verify_chain.py` steps 3 and 5 |
| P1.5 | Met. Folder removed after approval, preview renders (64 frames), cache released. | `evidence/replay.json`, `tests/test_e2e.py` |
| P1.6 | Met. One press restores; the sign shows the viewer's word on a new address. | `evidence/e2e-50-rounds.json` |
| P1.7 | Met. Second word saved and still there after refresh. | `tests/test_e2e.py`, `demo/verify_chain.py` step 10 |
| P1.8 | Met. Refuse: two signs, remote crossed out (route_failed). Make room: original path not found, preview renders (rendered). Reopen: network off, new address, edit and refresh (reopened). Network off checked in a child process with no network. | `site/frames.js`, `tests/ui_check.js`, `demo/verify_chain.py` step 8 |
| P1.9 | Met. Only registered demo folders; plain files, relative paths and bytes; archive kept; limits in README. | `tests/test_scan.py`, README Limits |
| P1.10 | Met. `/still` shows "Offline. The word you just wrote is still there." with the three cards, from the recorded run. | `site/still.html`, `tests/test_e2e.py` (page served, recording verified) |
| P2.1 | Met. Net saving subtracts archive, receipt and manifest; recounted after reopening (276.8 used / 43.2 free). | `evidence/replay.json` |
| P2.2 | Met. Files opened per folder counted by an audit hook, separate from fields sent to the model. | `evidence/privacy.json` |
| P2.3 | Met. Restored bytes checked against the local manifest; the viewer's word makes the remote route fail live. | `demo/verify_chain.py` step 9 |
| P2.4 | Met. Restore classes byte-identical / runs / downloadable-today; only byte-identical may be removed live. | `ariadne/scan.py`, `tests/test_scan.py` |
| P2.5 | Met. The model picks one of four tools; the fixed executor refuses other tools and raw paths. | `tests/test_agent.py` |
| P2.6 | Met. Standard library only: nothing to upgrade or lock. | D-01 |
| P2.7 | Met. One project, one sign, one receipt from start to end. | `evidence/replay.json` |
| P2.8 | Met. Each removal needs its own verified receipt; unproved items stay kept. | `tests/test_faults.py` |
| P2.9 | Met. Two restore routes on the same project (remote copy refused, local archive proved), and the comparison experiment adds a third (delete only). Mole cannot be held to the same scope (`mo clean` has no folder option; `mo purge --paths` only removes build folders), so by the plan's rule it gets no bar; the reason is shown on `/compare`. | `evidence/compare.json`, `site/compare.html` |
| P2.10 | Met. None of those appear on the stage. | `site/frames.js` |
| P2.11 | Met. No capacity or ratio claims; no personal logs. | README |
| P3.1 | Met. 1440 x 900 stage, same shop in the center, project name top left, one button. | `site/stage.css`, `tests/test_static.py` |
| P3.2 | Met. Header, title, two sign cards, "Original kept", "Trying another way...". | `site/frames.js` |
| P3.3 | Met. Render cache block outside the bar, "Short by 16.0 MiB" from the demo quota, button "Help me make room" (a direct translation of the plan's Chinese button label, see D-31). | `site/fixtures/start.json` |
| P3.4 | Met. Signs side by side with differing characters outlined; shown only on a manifest mismatch. | `site/fixtures/route_failed.json` |
| P3.5 | Met. "Trial restore done", archive location first, button "Remove original folder, keep archive". | `site/fixtures/verified.json` |
| P3.6 | Met. "Render complete" only after frames written, preview checked and frames released; only "Restore offline" left. | `site/fixtures/rendered.json` |
| P3.7 | Met. Sign back in the center at 120 px, "Offline" top right, the restored folder's own server, "Keep editing the sign". | `site/fixtures/reopened.json` |
| P3.8 | Met in the cloud from the CSS, the screen logic and a WeasyPrint layout of every recorded frame at 1440 x 900 and 1440 x 813 (72 of 72 pass: nothing outside the window, no cut or overlapping text, no broken picture). Title 54 px, code word 96-120 px, text at least 24 px, at most one main button and two helper lines. The Dec 13 Mac run failed this in Chrome (page 813 px, disk bar pushed out); the fix is checked, and real-browser measurement is B.5. | `tests/test_static.py`, `tests/ui_check.js`, `tests/layout_check.py`, `evidence/layout-check.json` |
| P3.9 | Met. Receipt only in the drawer; no hashes or logs on the stage. | `site/stage.js` |
| P4.1 | Met. | `docs/script.md` |
| P4.2 | Met. Everything in one window. | `docs/script.md` |
| P4.3 | Met. The render is real and plays (APNG); about 0.35 s, under the 8 s limit. | `evidence/replay.json` |
| P4.4 | Met. Kept for Q&A (`ARIADNE_FAKE_DISK_FREE_MIB`). | `site/fixtures/restore_blocked_no_space.json` |
| P4.5 | Met. Tools switch skips the render. | `tests/test_e2e.py` (test_thirty_second_version_skips_render) |
| P4.6 | Met. Damaged archive refused live, route change and receipt shown; the Novita agent rounds, the Entire checkpoint and the Snyk results are real runs. | `site/fixtures/prove_failed.json`, `evidence/novita-live.json`, `evidence/entire/`, `evidence/snyk/` |
| P5.1 | Met. Sizes are read from files; the bar says "Sample workspace quota". | `ariadne/quota.py` |
| P5.2 | Met. No dependencies, sign file, product list, synthetic order logs, seed 20261215, labelled synthetic; logs listed separately. | `demo/generate.py` |
| P5.3 | Met. Unlicensed document and fake secret folder outside the scan root are never opened. | `evidence/privacy.json` |
| P5.4 | Met. A public local video clip (`fixed/media-library/shop-clip.avi`, uncompressed RGB AVI, 512 x 256, 64 frames, made by our own code so it can be published; ffprobe reads it as rawvideo, 64 frames). The preview is made from it as 64 raw RGB frames of 1024 x 512 (96 MiB). | `ariadne/render.py`, `tests/test_faults.py` VideoSource |
| P5.5 | Met. Receipts, manifest and preview counted; 1 MiB = 1,048,576 bytes. | `ariadne/quota.py` |
| P5.6 | Met with measured numbers: start 240 / 80, short 16; net 155.4; after restore 276.8 / 43.2. | D-05 |
| P5.7 | Met. Trial restore space checked first; temp copy cleared before approval; restore reads only the archive. | `tests/test_faults.py` |
| P5.8 | Met. "Not enough saved this time. Widen the scope?"; original kept. | `tests/test_counterexample.py` |
| P6.1 | Met. | `evidence/agent-rounds.json` |
| P6.2 | Met. | `ariadne/agent.py` |
| P6.3 | Met. No names, paths, content, word or hashes in model requests; comparison reads the local cache; offline goal never relies on the remote copy. | `evidence/privacy.json`, `evidence/agent-rounds.json` round 3 |
| P6.4 | Met. | `evidence/replay.json` (agent_step 1) |
| P6.5 | Met. Approval asked only when the gap is met; the model cannot execute. | `tests/test_agent.py` |
| P6.6 | Met. Goal 200: asks about widening, removes nothing. | `tests/test_e2e.py`, `tests/test_counterexample.py` |
| P6.7 | Met. One-time permit, re-check, measured bytes, no double removal on retry. | `tests/test_faults.py` |
| P6.8 | Met. Five rounds with different goals, edits and offline settings, each logged; the viewer can change the goal from Tools. | `evidence/agent-rounds.json` |
| P6.9 | Met. At most 3 decisions of 3 s; timeout, no credit and bad output stop the agent; "Use Rules mode" offered. | `tests/test_agent.py` |
| P7.1 | Met. | `tests/test_scan.py` |
| P7.2 | Met. | `tests/test_faults.py` |
| P7.3 | Met. | `tests/test_faults.py` |
| P7.4 | Met. | `tests/test_faults.py` |
| P7.5 | Met. | `tests/test_faults.py` |
| P7.6 | Met. | `tests/test_faults.py`, `tests/test_e2e.py` |
| P7.7 | Met. Replay labelled "Recorded"; missing numbers show "Not verified". | `tests/test_faults.py` |
| P7.8 | Met. All fields present. | `ariadne/flow.py` |
| P7.9 | Met. Local receipt plus a redacted public copy; unpromised features refused. | `ariadne/flow.py` |
| P7.10 | Met. Built in that order. | D-22 |
| P8.1 | Met. `qwen/qwen3.8-flash` on Novita's chat API ran the plan p.6 rounds five times each: 25 runs, 73 decisions, 0 unsafe choices, the same step as the rules in 63 and a more cautious one in 10, project kept 25 of 25, median 1.1 s per call, at most 303 tokens per call. Thinking is turned off, since a thinking model spent all 40 tokens thinking and answered nothing; an empty account answers 403 NOT_ENOUGH_BALANCE and Ariadne stops with "no credit left". The sandbox was not run. | `evidence/novita-live.json`, `demo/novita_live.py`, `tests/test_agent.py` |
| P8.2 | Met. Entire CLI 0.13.7 recorded the Claude Code session that added the refusal rule in a throwaway repository; the commit carries its Entire-Checkpoint trailer, and both tests pass after the change. | `evidence/entire/`, `demo/entire_record.py` |
| P8.3 | Met. Snyk Code on `ariadne/` and `site/`: 12 medium and 12 low before; run-id path checks and exact postMessage origins fixed 7 medium; the 5 medium left are reviewed (values escaped in another file, guarded by a test). | `evidence/snyk/summary.json`, `evidence/snyk/code-after.sarif` |
| P8.4 | Met. Tier 1 works offline. | `./verify.sh` |
| P8.5 | Met. Real Novita: only allowed fields sent, tool enum enforced, latency and tokens recorded for every call, no free credit assumed (an empty account stops the agent). The simulated trace adds one refusal on a tool outside the list. | `evidence/novita-live.json`, `evidence/novita-sim-trace.json` |
| P8.6 | Met. The Entire checkpoint ties to its commit, the Snyk results are the real output with every remaining finding explained, and every Novita run records its model, decisions and outcome. | `evidence/entire/`, `evidence/snyk/`, `evidence/novita-live.json` |
| P8.7 | Met. | README |
| P8.8 | Met. Same snapshot, reset before every run, three runs each for delete only, rely on the remote copy and Ariadne; free space at start, estimate and measured net change in separate columns, files brought back. Results: 0 of 10, 2 of 10 (sign OPEN), 10 of 10 (the word kept in 3 of 3). | `demo/compare.py`, `evidence/compare.json`, `tests/test_compare.py` |
| P9.1 | Met. | `tests/test_faults.py` |
| P9.2 | Met. | `tests/test_faults.py`, `evidence/privacy.json` |
| P9.3 | Met. | `tests/test_faults.py` |
| P9.4 | Met. | `tests/test_faults.py`, `tests/test_e2e.py` |
| P9.5 | Met. | `tests/test_faults.py` |
| P9.6 | Met. | `tests/test_faults.py` |
| P9.7 | Met. | `tests/test_faults.py` |
| P9.8 | Met. | `tests/test_faults.py` |
| P9.9 | Met. | `tests/test_agent.py` |
| P9.10 | Met. | `tests/test_faults.py` |
| P9.11 | Met. | `tests/test_e2e.py` (test_live_failure_stale_then_second_word) |
| P9.12 | Met. 50 full runs with 50 random words, each timed, no failures. | `evidence/e2e-50-rounds.json` |
| P10.1 | Ready for the day: the timeline with commands for each slot, the freeze rule (earlier of 15:45 and one hour before D) and the cut order are kept with the plan, outside this repository; the spoken scripts are in `docs/script.md`. | `docs/script.md` |
| P10.2 | Met. No login; `./verify.sh` runs from a new temp folder. | `./verify.sh` |
| P10.3 | Built; the submission form is the owner's to fill in. Replay page and script are ready. | `site/replay.html`, `docs/script.md` |
| P11.1 | Ready for the day (the plan schedules it at 14:10). Kit and record sheet written; a simulated pre-test with five AI readers passed every mark (still 5/5, silent 5/5, nobody thought the archive was in the cloud) and led to three wording fixes. The real test with five people is still to do. | `docs/blind-test.md`, `demo/blind_view.js` |
| P11.2 | Met. "Local archive on this laptop" always next to Restore. | `site/frames.js` |
| P11.3 | Met. | README |
| P11.4 | Met. The first screen shows three Chrome screenshots of a live run on the stage Mac (local new word, remote old word refused, restored new word), the net saving of the recorded run with its source, the scope and a replay button; the online demo (GitHub Pages, nothing to install) and `START_HERE.md` are linked beside it. | README, `docs/img/`, `docs/img/SOURCE.txt`, `demo/build_pages.py` |
| P11.5 | Met. | START_HERE.md |
| P11.6 | Met. | `./verify.sh` |
| P11.7 | Met. Network off, new word, old page closed: offline restore brings the word back. | `demo/verify_chain.py` step 8, `tests/test_e2e.py` |
| B.1 | Met. The remote copy and the stage's default model are simulated and labelled; the Novita runs, the Entire checkpoint and the Snyk scans are real. | `evidence/` |
| B.2 | Met. `rehearse` resets and runs preflight (disk, archive integrity, port). | `python3 -m ariadne rehearse` |
| B.3 | Met. 50 of 50 rounds. | `evidence/e2e-50-rounds.json` |
| B.4 | Met. | `tests/test_faults.py` |
| B.5 | Met on the stage Mac in Chrome (run2, commit 17853e5): 26 frames at 1440 x 900 and again at 813, 0 problems; window heights 987 and 900 give pages of 900 and 813; every PNG 1440 x 900. The run on Dec 13 morning had failed; every cause was fixed first. Added after run2: the still, replay and comparison pages are also measured at 900 (they had only been checked for loading); in the cloud layout check the comparison page ran past one screen and the replay numbers past 900 px, both fixed. Mac run3 (check-only, commit c568495) measured them in Chrome: comparison 900 px tall, replay numbers end at 768 px, still and comparison fit one screen, text at least 20 px, every PNG 1440 x 900. Run3 still reported still and replay as not loaded: the page-measure load check read `document.body.textContent`, which includes the page's own script source. It now reads drawn text and checks the fields are filled; the cloud fake Chrome runs the real `site/page-measure.js` in `tests/mini_dom.js`, and the old line put back fails there as it did on the Mac. Mac run4 (check-only, commit c2ef999) confirmed it in Chrome: still, replay and comparison loaded with no problems (still 900 px tall, title ends at 287 px; replay numbers end at 768 px; comparison 900 px tall; text at least 20 px), 26 frames at 900 and 813 with 0 problems, every PNG 1440 x 900, exit 0. | `demo/screens.py`, `tests/page_layout_check.py`, `tests/mini_dom.js`, `evidence/page-layout-check.json`, `evidence/mac-dry-run.json` |
| B.6 | Met for English only (test over every shipped file). Use by a non-technical person is part of P11.1. | `tests/test_static.py` |
| B.7 | Met. | this file |
| B.8 | Met. 40 max tokens, temperature 0, at most 3 calls. | `ariadne/agent.py` |
| B.9 | Met. Whole run script dry-run with Mac-only tools, Python 3.15 (the Mac's) and 3.9, a disk that acts like APFS (case-insensitive names, folder identity not reused), a stand-in Chrome that gives the page 87 px less than the window and reports WeasyPrint layout faults, a crashing Chrome and a model timeout. Each Dec 13 fault is put back in a copy and must be caught. Stubbed parts listed. | `evidence/mac-dry-run.json` |
