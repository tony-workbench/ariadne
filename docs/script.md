# Stage script

One presenter, one browser window (P4.2). Before going on: `python3 -m ariadne rehearse`, then `python3 -m ariadne start --open`.
Timings in brackets are from the recorded run in `evidence/replay.json` (cloud machine, simulated model); rehearse on the stage laptop and adjust.

## 60 seconds (default)

| Time | Presenter and screen | Line |
|------|----------------------|------|
| 00-05 s | The preview that cannot render for lack of space, next to the old project. Disk bar: 240 of 320 MiB used, render short by 16 MiB. | "I need space to render this clip. Can I clear my old shop project?" |
| 05-12 s | Ask a viewer for a short word. Type it on the shop sign, save, refresh; the sign shows the word. | "Give me a word. I'll put it on this sign and save it locally." |
| 12-19 s | Press **Help me make room**. Left: the new word. Right: OPEN. Original kept. [remote refused about 0.3 s after the press] | "GitHub still says OPEN. If I trust that copy, I lose your edit." |
| 19-28 s | The agent changes route. Open the short "Trial restore done" result. [about 2.5-3.3 s] | "Ariadne tried another way. It packed the project, unpacked it, and checked every file." |
| 28-36 s | Press **Remove original folder, keep archive**. The folder disappears, the preview renders and plays, cache released. [removal plus render about 0.8 s] | "Now I can remove the working folder. The archive stays. The render works." |
| 36-43 s | Close the old shop window and turn the network off. The old path is gone; the archive is still there. | "Tomorrow I need the shop again. The folder is gone, and I'm offline." |
| 43-50 s | Ask the viewer to press **Restore offline**. It unpacks into an empty folder, checks every file and starts a new server. [about 0.9 s] | "Tap Restore. Let's see which sign comes back." |
| 50-56 s | The shop reopens on a new address. Pause two seconds. Point at the viewer, add "!" to the sign and save. | "Recognize that word? It's yours. And I can keep working." |
| 56-60 s | Stay on the new sign and the receipt. | "Before Ariadne clears it, it gets it back once." |

The render here takes about 0.35 s, well under the 8 s limit in P4.3, so the 60-second version stays the default.

## 30 seconds (P4.5)

Open **Tools** (next to the disk bar) and press **30-second version: skip the render** before the word.

1. Word on the sign (as above).
2. Help me make room: GitHub says OPEN, refused.
3. Trial restore done: every file checked.
4. Remove original folder, keep archive: "Original folder removed." Read the net saving off the screen.
5. Restore offline: the shop reopens with the word.

Line to close: "Ariadne makes room on your laptop by proving it can bring your work back, including the edit you never pushed."

## 3 minutes (P4.6)

1. The 60 seconds above, unchanged.
2. Reset, new word. Open **Tools** (next to the disk bar) and press **Damage the next archive**, then Make room. The archive is cut short on purpose; the trial restore fails, the original stays and there is no remove button. "It would rather keep everything than trust a broken copy."
3. Explain the route change: the agent first compared with the remote copy (1 changed file), then chose to prove a local archive. It can only pick from four tools and never runs a command. Show the agent steps in the receipt.
4. Open the receipt: files checked, archive location, reopen test, space change. Then the three sponsor artifacts, each with its honest label:
   - Novita: `evidence/novita-live.json` (25 real runs of the agent rounds: 0 unsafe choices, project kept every time).
   - Entire: `evidence/entire/` (the real checkpoint of the Claude Code session that added the refusal rule, its transcript and commit).
   - Snyk: `evidence/snyk/summary.json` (Snyk Code on `ariadne/` and `site/`: 12 medium before, 5 after; the 5 are reviewed).
5. 20 seconds for the viewers: let one of them change the goal (Tools: goal 200 MiB, Set goal) and press Make room: "Not enough saved this time. Widen the scope?" Nothing is removed.

## The one live failure (P9.11)

After "Trial restore done", let the viewer change the sign again, then press Remove. The screen says "That receipt belonged to the previous version." Press **Check again**, then Remove and Restore: the second word comes back.

## Q&A only

- Restore with too little space: `ARIADNE_FAKE_DISK_FREE_MIB=10` before start, then Restore. It names the shortfall and keeps the archive.
- Same-name folder: Restore refuses to overwrite and suggests `projects/shop-app-restored-2`.
- Media-heavy project: `python3 -m ariadne counterexample`.
- "Why remove the whole folder when only 16 MiB were missing?" The archive is a fifth of the folder's size (36.6 of 192 MiB), so swapping the folder for its proved archive frees 155.4 MiB at once, and the folder can always come back from the archive. (The simulated blind pre-test in `docs/blind-test.md` found this was the main open question.)
- "Is the archive a backup?" No. It stays on this laptop, as the label next to Restore says; it protects against clearing space, not against a broken disk.
- Comparison of three ways to make room on the same snapshot, three runs each: open `/compare` (Tools drawer). Delete only brings back 0 of 10 files, the remote copy 2 of 10 with OPEN, Ariadne 10 of 10 with the viewer's word.
