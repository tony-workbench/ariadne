# Blind test kit (plan page 11)

Five people who did not work on Ariadne. Write down only their first sentence. Do not say "compress", "safe" or "restore" before they answer.

## What to show

1. The five-second still: start the stage, do one run, then open `http://127.0.0.1:8765/still` (or `/still?src=replay-sample.json` for the recorded run). Show it for five seconds, then hide it.
2. A silent run: the 60-second script from `docs/script.md` with the sound off (a screen recording, or live without talking).

## Questions and pass marks

| Test | Ask exactly | Pass mark |
|------|-------------|-----------|
| Five-second still | "What just happened to that project?" | At least 4 of 5 say the project made room and can still come back, not only "it cleaned the disk". |
| Silent run | "How do you know the one that came back is the latest?" | At least 4 of 5 mention the word they typed or the change the remote copy was missing. If not, make the sign difference bigger. |
| Misunderstanding check | "Where is the archive? Could it be saved if the disk broke?" | Anyone who thinks it is backed up in the cloud means the "Local archive on this laptop" label must stay next to Restore (it already does). |
| Rhythm check | "At which moment did you start to believe it?" | Write the time down. If every answer comes after the talking, re-cut the actions so the silent version works on its own. |

## Record

| Person | Still: first sentence | Silent: first sentence | Archive answer | Moment | Pass? |
|--------|-----------------------|------------------------|----------------|--------|-------|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |
| 4 | | | | | |
| 5 | | | | | |

The real test needs five people. The plan schedules it on the event day (14:10 to 15:00).

## Simulated pre-test (not people)

Run on 2026-12-13 before the real test, to find wording problems early. Five fresh AI readers, each told to play a non-technical person (teacher, nurse, retired bakery owner, art student, accountant), saw only the text of the still and of the eight silent screens (`node demo/blind_view.js` prints exactly what the screens say). They could not see the code or any document. This is not a blind test with people and does not replace it.

| Reader | Still: made room and can come back? | Silent: names the typed word or the old remote copy? | Thinks the archive is in the cloud? | Believed it at screen |
|--------|------|------|------|------|
| Teacher | Yes | Yes (KIWI 7, files match) | No (same laptop) | 5 (trial restore before removal) |
| Nurse | Yes | Yes (KIWI 7, GitHub still OPEN) | No | 8 (sign back) |
| Retired bakery owner | Yes | Yes (KIWI 7) | No | 8 |
| Art student | Yes | Yes (KIWI 7 vs GitHub OPEN) | No | 5, fully at 8 |
| Accountant | Yes | Yes (KIWI 7 vs GitHub OPEN) | No | 8 |

Against the pass marks: still 5 of 5, silent 5 of 5, nobody thought the archive was in the cloud, and every "moment" came from the silent screens, not from talking.

What the readers found confusing, and what changed:
- "Archive kept" on the still did not say where. Now "Archive kept on this laptop".
- "Not committed" meant nothing to them. Now "Not on GitHub yet".
- "Net saved" in the still footer. Now "Space freed this run".
- Still open, for the presenter to say out loud: why making room for a video means removing the shop folder, and why it frees 155.4 MiB when only 16 MiB were missing (the archive is smaller than the project, and the whole folder goes). Words like MiB and "render" are kept because the plan's screens use them; the script explains them in one line.
