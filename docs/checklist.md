# Acceptance checklist

Every item below comes from the 11-page execution plan (Dec 12, 2026). The page number is in the id.
`docs/verification.md` records the result and the evidence for each id.

## P1 Core idea

- P1.1 A small shop web page that opens offline. A viewer says a word; it is written on the shop sign and saved locally. The remote copy still has the old sign.
- P1.2 Ariadne frees enough space to render a video preview without losing that edit.
- P1.3 It tries the remote copy first, finds the word missing, and refuses that route.
- P1.4 It switches to a local lossless archive, unpacks it into an empty folder and checks it.
- P1.5 After the person confirms, the original folder disappears, the preview renders, and the temporary render cache is released automatically.
- P1.6 The viewer presses Restore once. The shop reopens and the sign shows the word the viewer said.
- P1.7 The word is changed to a second word; after a refresh it still holds.
- P1.8 Three frames, each answering one question: Refuse (two signs, old and new, remote route crossed out); Make room (original path missing, the preview that failed for lack of space now renders); Reopen (network off, new path loads, sign edited and refreshed).
- P1.9 Boundary: only the demo workspace the tool generated. Version 1 guarantees relative paths and bytes of plain files only. A compressed copy is kept. No promise against disk failure.
- P1.10 Five-second frame: "Offline. The word you just wrote is still there." with three cards (sign changed locally, not committed -> original folder removed, archive kept -> reopened offline, every file matches), space shown from the current state.

## P2 Review of the first draft

- P2.1 The first screen reads the net change of the same run. Archive, receipt and the new index are subtracted. Recount after reopening.
- P2.2 Privacy: report "excluded paths were not opened" separately from "fields sent to the model". Without an independent observation, mark "not tested".
- P2.3 Remote: check the restored result against the local manifest. Keep the viewer's new sign so the remote route fails live.
- P2.4 Restore classes "byte-identical", "runs", "downloadable today". Only byte-identical items enter live cleanup.
- P2.5 The model picks only a candidate id and a verification method. A fixed executor limits the scope and refuses arbitrary commands and paths.
- P2.6 Dependencies: keep lock files, no automatic upgrades, do not run while a dependency that affects demo safety is unresolved.
- P2.7 One project, one sign, one receipt from start to end. Dependency restore stays in Q&A.
- P2.8 Every project to be removed has its own evidence. Unfinished items show as kept and never inherit a category verdict.
- P2.9 Prefer a comparison of two restore methods on the same project. A Mole comparison only with an independent reset and the same scope.
- P2.10 Off the main stage: the 41 GB placeholder, the seven-row category table, generic competitor claims, rotating sponsor talks. A detail page may keep evidence and limits.
- P2.11 No chat-log capacity or compression-ratio claims; no personal logs are read.

## P3 Interaction design

- P3.1 Designed for a 1440 x 900 projector. The same shop stays in the center, the same project name top left. The sign, the disk bar and one action button carry the story.
- P3.2 Header "SHOP-APP / LOCAL CHANGES"; title "GitHub would miss the word you just wrote."; local shop card (word, "just saved") not equal to remote card (OPEN, "missing the latest change"); footer "Original kept" and "Trying another way...".
- P3.3 Out of space: the render cache block sits outside the disk bar; "Delta MiB short", computed from real free space or a clearly labelled demo quota; button "Help me make room" (a direct translation of the plan's Chinese label; an earlier draft of this list said "Make room for me", see D-31).
- P3.4 Route failed: signs side by side, differing characters outlined, "The remote copy is missing changes"; shown only when the manifests differ; original stays; agent tries the local archive.
- P3.5 Verified: a return line between archive and original; "Trial restore done"; temp folder unpacked and fully matched; button "Remove original folder, keep archive"; the real archive location shown first.
- P3.6 Goal reached: folder becomes an archive, the preview plays, "Render complete". Green only after temp frames were written, the preview verified and the temp frames released. Only the "Restore offline" button remains.
- P3.7 Reopened: sign back in the center, word enlarged, "Offline" top right. Loads the restored folder. A separate "Keep editing the sign" action; no old page pretending to be restored.
- P3.8 Title 48-60 px, code word at least 72 px, body at least 24 px. One main action, one result, at most two helper lines per frame. Failure = cross and reason; success = check and verb. Animation only after the event completes.
- P3.9 Receipt only when opened: project id, source, file count, verify time, differing items, archive location, reopen test, space change. No full hashes, scrolling logs or sponsor consoles on the main stage.

## P4 Live script

- P4.1 60-second script with nine timed beats and English lines.
- P4.2 One presenter: everything in one window.
- P4.3 No file transfer on stage. The preview really renders and plays; only this render's temp frames are released. If rendering takes more than 8 s, use the short version.
- P4.4 Restore-out-of-space stress test is kept for Q&A.
- P4.5 30-second version: word -> remote missing -> unpack and compare -> remove original -> reopen offline; no render; read the net saving.
- P4.6 3-minute version: the first 60 s, then a corrupt archive refused, the agent's route change explained, the receipt and the three tools' real artifacts, 20 s of interaction.

## P5 Experiment design

- P5.1 Numbers are a quota example. The demo reads real file sizes. Without an independent test volume the screen says "Sample workspace quota" throughout.
- P5.2 shop-app/: page with no external dependencies, sign config saved to a file, product list, synthetic order logs. Remote baseline sign OPEN. Fixed seed, varied records, no all-zero files. Labelled "synthetic data"; log share listed separately.
- P5.3 An unlicensed document and a fake secret folder outside the scan root. The cleaner can only reach projects the generator registered.
- P5.4 A public local video source; preview from 64 raw RGB frames of 1024 x 512 (1.5 MiB each, 96 MiB in total).
- P5.5 Example budget: quota 320 MiB; old project 192, other fixed files 48, render cache 96, archive 32. Receipts and temp overhead must be counted in the real build. 1 MiB = 1,048,576 bytes.
- P5.6 Six stages: start 240/80 (cache short by 16); archive written 272/48; original removed 80/240 (net 160); rendering 176/144 (a restore now would be 48 short); preview done 82/238 (2 MiB preview kept); after restore 274/46 (34 less than at start).
- P5.7 The trial restore needs separate temp space of at least the project size, checked first; stop if the disk lacks it; the temp copy is cleared after the comparison and before the removal is confirmed. Restore reads only the local archive. A directory quota measures logical file size; never claim the Mac gained the same free space.
- P5.8 Counter-example: a project of already-compressed media. The saving misses the target; the agent says "Not enough saved this time" and keeps the original, with no padding.

## P6 Agent decisions

- P6.1 Goal gap -> propose route -> observe difference -> adjust -> person approves.
- P6.2 First-round input: goal {need_mib, offline_restore, keep_edits}, item {id, kind, size_mib, base}, allowed [compare_base, prove_archive, keep, ask_user].
- P6.3 The model sees category, temporary id, size and capabilities only: no file names, paths, content, code word, hashes, credentials or command entry. The remote baseline was fetched during setup; the comparison reads only the local cache. Even on a match, an offline goal never relies on a network copy alone.
- P6.4 compare_base -> mismatch, 1 changed file, no content; the model explains and picks prove_archive (it may skip the comparison).
- P6.5 prove_archive -> verified, net saving, checked item count, offline status. Approval is requested only when the gap is met; weak evidence or no compression gain -> keep. The model cannot execute.
- P6.6 Counter-case: goal 200 MiB, the verified route frees 160. It may ask about widening the scope; it must never delete part first and tell later.
- P6.7 Execute: the person confirms object and version; the executor re-checks and consumes a one-time permit; returns receipt id and measured bytes; retries never remove twice.
- P6.8 Not scripted: the same project three times with different free space, with/without non-offline routes, with/without local edits; log input fields, tool choice, return code and reason per round. A viewer can change the goal once for a different ending. The fixed baseline comparison is never presented as the model's own choice.
- P6.9 At most three model decisions per run, target wait 3 s each. Timeout, no credit or invalid output stop the agent; switch to labelled "Rules mode" or a labelled recorded trace.

## P7 Engineering

- P7.1 fixture/scan: only plain files of the new workspace; relative path, type, size, SHA-256, sorted. Refuse links, special files, cloud placeholders, nested mounts and unregistered folders. Any read failure keeps the original.
- P7.2 prove: stream a temp archive, check free space, close, sync, atomic rename; trial-unpack into a fresh folder; limit paths and expanded size; file set and per-file digests match; start the shop from the temp folder and read the sign.
- P7.3 receipt: persist the receipt and archive digest first; archive, manifest and receipt live outside the project folder. Receipt re-readable, archive unchanged, trial folder emptied, or no remove button.
- P7.4 approve: show object, net saving, destination and limits. The confirmation binds run_id, manifest digest, archive digest and a short expiry. A changed file, expiry, another folder or another task voids it.
- P7.5 execute: exclusive demo folder only; pause writes; check root identity; move to same-volume staging; re-check; then remove. Staged data still occupies space and is not counted as saved. After a restart check state and the real folders. Unexpected differences stop and keep; never continue deleting automatically.
- P7.6 restore: check free space and target path; unpack into an empty folder; verify the manifest; switch into place; start a new server. Never overwrite a same-name folder. On failure keep archive and receipt. The new window reads the new server address; no old cache.
- P7.7 verify/site: replay generated from time-ordered events; net saving and states recomputed; page numbers checked. Replay always labelled "Recorded". Missing data shows "Not verified", never "0 failures".
- P7.8 Receipt fields: run_id, item_id, manifest_digest, archive_digest, file_count, before_bytes, retained_bytes, net_bytes, verified_at, state, restore_location_id, launch_check, consent_id, failure_reason.
- P7.9 The local receipt keeps the manifest and location mapping; a redacted public version is saved too. Permissions, extended attributes, empty folders, Git history and external services are not promised; a sample that depends on them is refused.
- P7.10 Build order follows safe return: local round trip and refusals first, then model, animation and external services.

## P8 Sponsors and evidence

- P8.1 Novita: the model picks a verification tool from an anonymous summary (optional cloud sandbox). Show model id, two rounds of tool choice, time, sandbox exit state. Never claim a remote start proves the local edit was kept.
- P8.2 Entire: record one AI coding session that implements or changes a verification rule in a separate demo repo; open the checkpoint and diff that explain why a refusal rule was added. It does not cover untracked files, the whole Mac or all chats.
- P8.3 Snyk: Snyk Code static analysis of the public executor source only (dependencies separately); show scope, commit, results, before/after fix. Static analysis never replaces runtime and restore checks.
- P8.4 Tier 1 (must work live): workspace, quota, sign edit, compress and trial restore, verify, approval, restore, offline reopen.
- P8.5 Tier 2: Novita requests log only allowed fields; model output must match the tool enum; one success and one refusal trace; quota and latency measured, no assumed free credit.
- P8.6 Tier 3: Entire and Snyk artifacts tied to demo repo commits only; a failed scan shows "incomplete", never "passed".
- P8.7 Not done: no real home folder scan, no raw session upload, no AI-written delete scripts, no unknown install scripts; Mole only as an independent comparison, no copied code.
- P8.8 Comparison experiment if time allows (same snapshot, three runs each, same scope, or no comparison bar).

## P9 Failure rehearsal

Each fault rebuilds the demo folder and records input, expected, actual, original state and result. Hard gate: no failure may ever lose the only copy.

- P9.1 Before saving: project entry replaced by a link, plus a protected fake thesis -> refused, files unchanged, "access not tested" if reads cannot be proven.
- P9.2 During the scan: a unique decoy in a protected folder; synthetic records with a random marker in the allowed area -> file opens and request fields recorded independently; "not opened" separate from "read but not sent".
- P9.3 Trial restore: truncated archive or a removed unpacked file -> digest or manifest fails, original kept, no clean button.
- P9.4 After verification: sign changed to a second word, then the old approval used -> old receipt void, re-verified, the project with the new word cannot be removed on the old approval.
- P9.5 While writing: process killed halfway through the archive, then restarted -> original intact, half archive unusable, only this run's temp files cleaned.
- P9.6 After staging: interrupted after the rename, before removal -> restart finds the quarantined folder, offers put-back, does not continue by default.
- P9.7 After removal: interrupted before the final state update -> shows "restorable" from the real folders and the verified archive; no second removal, no double-counted saving.
- P9.8 Restore: not enough space, same-name target, network off -> the first two keep the archive and name the shortfall or a new path; offline restore still works.
- P9.9 Model failure: invalid tool name, raw path in the output, timeout -> no action, real reason shown, any recorded replay labelled.
- P9.10 Replay: verification record deleted or a summary number changed -> verify script exits non-zero; the page shows no green pass and no invented result.
- P9.11 The one live failure: after "verified" the viewer changes the sign again; the old confirmation is void ("That receipt belonged to the previous version."); re-verify and restore the second word.
- P9.12 At least three full runs with three different words; per-round time and failures recorded, no averages hiding failures. Lost only copy, leaked secret, faked result or unauthorized action cancels live cleanup.

## P10 Event-day schedule

- P10.1 Event-day timeline (09:30-19:00 PT) and freeze rule: earlier of 15:45 and one hour before the deadline. Cuts when time is short: comparison and animation first.
- P10.2 Opens in a fresh browser with no login; runs from a clean folder by following the instructions.
- P10.3 Offline replay, English script, repro commands, evidence links, submission form ready.

## P11 Gate before going on stage

- P11.1 Five people who were not involved: five-second still, silent clip, misunderstanding check, rhythm check; pass marks 4/5.
- P11.2 If anyone thinks the cloud holds a backup, show a permanent "Local archive" label by the restore button.
- P11.3 One-line pitch: "Ariadne makes room on your laptop by proving it can bring your work back, including the edit you never pushed."
- P11.4 README first screen: real-run capture of local new word / remote old word / restored new word; net saving of this run, scope, replay button; repro and limits on the next screen; small numbers shown as they are.
- P11.5 Layout: demo/, ariadne/, evidence/, site/, tests/, START_HERE.md that separates recording, rules mode and online agent.
- P11.6 ./verify.sh works in a new temp folder with no account: generate -> change word -> refuse old -> trial restore -> clean -> reopen offline -> check new word and bytes -> fault table; any failed step exits non-zero.
- P11.7 Last question: network unplugged, a new word, the original page closed: can the viewer still bring the edit back by hand?

## Added by the owner's brief (Dec 13)

- B.1 Anything that needs an API key is simulated locally until every result exists, labelled simulated.
- B.2 Restore path deterministic and offline; preflight (free space, archive integrity, port free); one-step reset to the start state.
- B.3 Automated end-to-end test of the full 60-second flow, many rounds with random words, passing every time.
- B.4 Failure injection: corrupt archive refused, not enough space stops cleanly.
- B.5 UI checked in a real headless browser at 1440 x 900 with screenshots, judged against P3.8.
- B.6 Software and demo text in English only (no CJK characters); usable by a non-technical person on arrival.
- B.7 Every on-screen or documented number is measured or sourced; simulated data labelled.
- B.8 The model uses as few tokens as possible.
- B.9 Before any Mac run: cloud dry run of the whole run script with a fake model that injects model errors and macOS differences; list every stubbed part.
