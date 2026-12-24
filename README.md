# Ariadne

**Free up your Mac. Delete only what has a tested backup.** Ariadne packs a folder, unpacks the backup again as a test, and compares everything with the original. It never deletes the original: that is up to you.

[![Watch the video: a folder is deleted and comes back exactly as it was](site/ariadne.jpg)](https://tony-workbench.github.io/ariadne/ariadne.mp4)

**0 of 1944** deliberately damaged backups passed the test, each with a single bit changed anywhere in the file.

▶ **[Watch the video](https://tony-workbench.github.io/ariadne/ariadne.mp4)**: 80 seconds, with sound and subtitles. Or **[try it on a sample folder](https://tony-workbench.github.io/ariadne/)** in your browser. Write a note into its sample folder, let the page delete it and bring it back, then break the backup and see the delete refused.

## Back up a folder of your own

You need Python 3.9 or newer, from [python.org](https://www.python.org/downloads/macos/). Nothing else. Tried on macOS 26 and 27.

1. Get [Ariadne.zip](https://tony-workbench.github.io/ariadne/Ariadne.zip), open it and double-click **Ariadne**.
2. This version is not signed with Apple, so macOS stops it the first time. Click **Done**. In System Settings, **Privacy & Security**, click **Open Anyway**, then open it again.
3. A page opens in your browser. Choose a folder and click **Back up…** next to what you want to delete.
4. Click **Choose a place** for the backup. Use a second disk, a USB stick with enough room will do: a backup on the same disk is lost with it when that disk fails. For a moment, the test needs the size of the folder once more, on your Mac or, with **Test on another disk**, on any disk formatted as APFS; Ariadne tries it as soon as you choose it. A stick formatted as FAT32 holds no file of 4 GB or more; ExFAT does.
5. Click **Make and test the backup**, and wait for "The backup works". With the backup on another disk you can now move the original to the Trash; **Show the original in Finder** takes you there. The page says how much is free once you empty the Trash. Then the backup is the only copy: of photos you cannot replace, keep a second one.

**Your backups** lists each one with its date, its disk and what is known of the original, even after you deleted it. Those whose folder is gone come first. **Bring it back** first says how much room that needs and where the folder goes, then tests the backup and unpacks it, never over anything. There you can also test or bring back a backup that is not on the list.

From a copy of this repository, `python3 -m ariadne` opens the same page. These work without it:

```bash
python3 -m ariadne back-up "path/to/folder" "/Volumes/Backup"
python3 -m ariadne test-again "/Volumes/Backup/folder backup.zip" --original "path/to/folder"
python3 -m ariadne bring-back "/Volumes/Backup/folder backup.zip" "path/to/new folder"
```

They end with 0 and the result as JSON, or with 1 and the reason; `test-again` also ends with 1 when the original has changed or the backup is in the Trash, and `same_disk` says whether one broken disk would take both. `--test-on FOLDER` tests on another disk. For the page, `--folder FOLDER` opens a folder at once, and **Choose a place** then takes `--to FOLDER` without asking. There are also `--port NUMBER` and `--no-browser`.

## What it does

1. **Looks.** It lists the folders inside with facts you can check: size, number of files, newest change and kinds of files. Files of 100 MB and more that lie beside the folders are named too. Which of them can go, only you can say. It says "Can come back" only for the two cases below, after the tool made the folder again in a trial, and names such folders further down too.
2. **Says no when it has to.** If something in a folder could not be given back exactly, it names the file and the reason and makes no backup.
3. **Counts the room.** Before packing it says how much deleting the original will free with the backup in that place, how much a second disk would make of it, and how much space the backup and the test need on which disk. When room is short, you can put the test on another disk.
4. **Packs and tests.** The backup is read from the disk itself, not from the memory of your Mac, unpacked in a temporary folder and compared file by file. Until that has passed, it has a hidden name; if it fails, or you click **Stop** or close the window, it is removed. The end of the zip holds a fingerprint of all bytes before it, so any later change is found. A backup from an earlier version has none, and the page says that it was compared file by file. When a disk cannot be read past the memory, the page says so and asks you to connect it again and test once more.
5. **Shows the result.** Where the backup is, and how much deleting the original would free. Data that a file outside shares is not counted.
6. **Looks again.** "Backed up" is shown only with the time of a comparison just made, of the folder and of the backup. Otherwise it says "Changed since the backup", or that a program may still be writing in it. The Finder's own `.DS_Store` and empty `.localized` are in the backup and come back, but a change to them does not count.
7. **Keeps a list.** Names, places, dates and fingerprints of your backups, not your files, are in `~/Library/Application Support/Ariadne/backups.jsonl` on your Mac, which only you can read. **Clear the list**, at the bottom of **Your backups**, deletes that file; the backups stay.

Reading a folder can change the time that macOS notes for the last read of a file; the "last opened" of the Finder stays. Contents, names, other dates, permissions and tags stay as they are. macOS is told not to download files that are only with a cloud service. Nothing is sent anywhere: the program never goes online and needs no account or key.

## What comes back, and what is refused

| Kept and compared | Refused, with the reason |
|---|---|
| File contents and names | Files that a program is writing to at that moment |
| Folders, also empty ones, and Git history | Pipes, sockets and devices: connections between programs, not files |
| Modified and created dates, permissions, group | Files and folders that are only with a cloud service |
| Finder tags, colours, download marks and other extended attributes | Files with a second name outside the folder |
| Resource forks: a second content that older Mac files have | Files of another account, or of a group you are not in |
| Access lists: rules for single people, beside the permissions (an empty list is left out) | Set-id (a program runs as its owner), sticky (only the owner may delete), and flags only the system can set |
| Hidden and locked marks | Another disk mounted inside |
| Links, and files with two names inside the folder | Names that differ only by capitals or by how an accent is stored |
| | Names with a backslash or with characters that are not Unicode text |
| | Files, folders and attributes that cannot be read, and attributes that do not fit beside a file in the zip |

A link that leads out of the folder is kept as a link. What it leads to is not in the backup, and the page says so. **A photo library may hold only small versions**, with the full-size photos in iCloud alone: open Photos, choose Settings > iCloud > Download Originals to this Mac, and wait, before you back it up. Ariadne says how many are missing when the library shows it, otherwise that it cannot tell, and then does not lead you to deleting. The same for libraries of Music, TV, Final Cut and Lightroom, for Mail and Messages, and for Google documents, which are only links ([all of them](docs/decisions.md#libraries-that-hold-only-a-part)). **A folder on a disk for Windows** (ExFAT, FAT32) or in the older Mac format can be backed up, but Ariadne brings it back only to a disk with APFS, such as the one in your Mac. It says so before the backup and beside the result.

**Older versions of a document** (File > Revert To > Browse All Versions) are not in the backup and go with the original; the page says how many documents have some. "Date Added" starts anew, for the folder and all in it. [This list](docs/decisions.md#what-can-differ-when-a-folder-is-back) goes through everything that macOS keeps for a file, also outside it.

## Open a backup without Ariadne

`bring-back` returns everything in the table. Without Ariadne, it is an ordinary zip file, so any zip program brings back names and contents. `unzip` also brings back dates, permissions and links, but the one of macOS leaves out links that lead outside the folder it unpacks to; simple tools, such as Python's `zipfile`, do not. On a Mac this also brings back tags, resource forks and access lists, but not the dates and attributes of a link itself. If a file is named like another with `._` in front, `ditto` says "File exists" and leaves that one out; `unzip` and `bring-back` do not:

```bash
ditto -x -k "Old laptop backup.zip" "some folder"
```

Hidden and locked marks, created dates, fractions of a second and shared hard links have no place in a zip. They are listed in `ariadne-manifest.json` inside it.

Files with empty stretches, files that macOS keeps compressed, and duplicates made in the Finder, which share their data until one is changed, come back whole but each at its full size; the result says how much more room that is. Of shared data, the page says how much deleting frees for sure and how much at most. Photos and video hardly shrink. With the backup on the same disk, deleting them frees almost nothing.

## When it says "Can come back"

Only when every part of the folder is either compared or named as lost. Compared are the names and the whole content of its files, its folders, also empty ones, its links, and everything that hangs on them: permissions, group, locks, access lists, Finder tags, comments and other attributes. Dates, and what macOS notes about a download, do not come back, and the sentence on the page says so. One thing more or changed, or one that cannot be compared, and Ariadne does not say it. One file is left out, and the page then names it: `.DS_Store`, the Finder's view of a folder, when it begins like one of the Finder's. An empty `.localized` is named in the same way. Any other file of these names counts like every file.

| Folder | What makes it again | What has to be there |
|---|---|---|
| `node_modules` | `npm ci` | `package.json` and `package-lock.json` next to it, and npm's downloads of all packages in `~/.npm`. Every file, folder and link is one that npm makes from these, byte for byte |
| Any folder | `ditto` or `unzip` | A zip of the same name next to it, with every file and folder in it, byte for byte and with the same permissions |

The tool must also make it again here and today, in its usual way. That is known for the plain cases only, and about all others Ariadne says nothing:

- **npm** 10.9 without settings of your own that change what it installs; packages from npm's registry only, each asked for and in a version that fits everyone who needs it; none that is optional, made for one system or does something when it is installed; no scripts of the project that npm runs when it installs, no `overrides`, no workspaces.
- **A zip** that is not encrypted, with names that every program reads alike, and ordinary files and folders only.

**Expect no answer for many real projects.** One package made for one system is enough (`fsevents`, which Vite and Jest bring on a Mac), or one with a script at installation, or a new version number of the project since the last `npm install`. Such a folder is listed and can be backed up like any other.

Before it says so, Ariadne has the tool do it: npm, or `ditto` and `unzip`, make the folder again in a temporary folder from copies of the lists and downloads, or from the zip, and all of it is compared as a backup is. macOS lets the tool write only in that temporary folder, reach no network, ask no service of the system and start no other program; no script of a project or package runs. The temporary folder is cleared afterwards. If Ariadne was forced to quit, it is cleared before the next trial. Ariadne also says nothing while a program has a file of your folder, or of what it is made from, open for writing, or when a folder above it passes its access rules on to new files. The list is there at once, and each verdict appears when its trial is through. Folders of more than 4 GB, and a disk that would have less than 2 GB left, get no trial and no verdict. The [whole rule](docs/decisions.md#what-a-folder-consists-of) lists each part and each condition. If npm no longer keeps a download, the page says that it cannot tell.

Ariadne used to guess what other folders were. That failed on folders it had not seen, so it was removed; [the results are here](docs/decisions.md#why-ariadne-does-not-guess).

## Measured

An AI agent that saw the written rule and the earlier sets, but not the code, made 110 new folders, opened once, on the finished program: Ariadne said "Can come back" of 13 of the 30 that can, and wrongly of 0 of the 80 that cannot ([about the set](bench/blind-14.txt)). Afterwards two conditions for silence were added, and the answer for each of the 1010 folders below stayed the same. It is silent rather than wrong: of the 15 package folders that can come back it found 2. Eight more were left out because of how the set stores them, and are found when npm itself writes them, [folder by folder](docs/decisions.md#what-is-not-found). <!-- numbers: bench/result.json -->

**The two sets before that one failed**, each with 3 wrong answers. After `blind-12` a rule alone no longer decided, and the tool had to do it first, in a trial. In `blind-13` all three were a `__pycache__` of Python, for which there was no whole trial, so that case is gone. Of the six near-miss sets before these, three showed gaps, all closed since: [here they are](docs/decisions.md#the-sets-of-near-misses). All these sets were written by AI agents, not by people. Six older sets were made for guessing. Their packages, caches and installers are filler that nothing beside them proves, so Ariadne says nothing about those. Over all fifteen sets it finds 116 of 286; 42 of these are a `__pycache__`, which counts as not found.

`bench/` holds these 1010 folders. Over all of them:

| | Result |
|---|---|
| Folders changed by a check | 0 of 1010 |
| Losses not named, or wrong refusals | 0 of 1010 |
| Damaged backups accepted | 0 of 1944 |

Run it with `python3 bench/run.py bench/*.json`, on a Mac with npm 10.9. The tests also use 13 of the 15 cases of [Backup Bouncer](https://github.com/n8gray/Backup-Bouncer), a test suite for Mac backup tools. In 11 of them everything comes back, and two are refused by design: a sticky file and a pipe. The other two need an administrator password.

## Development

`./verify.sh` runs all checks, six at a time, and names every part that passed, could run only partly, was skipped or failed. `./verify.sh --all` fails when anything is skipped. Run that on a Mac before a change goes in: GitHub runs only what works on Linux. The browser tests need Playwright (`pip install playwright && playwright install chromium`), and one test of the website's code needs Node. To try the program without touching your own list of backups, start it with `ARIADNE_RECORDS=/tmp/try.jsonl python3 -m ariadne`; everything else it writes goes where you tell it, or into the temporary folder. `ruff check .` and `pyright` check the style and the types.

`ariadne/` is the program, `site/` the website and `bench/` the benchmark. `make_download.py` and `make_pictures.py` make the download and the pictures. These variables of the environment are read: `TMPDIR`, where the temporary folders are made; `npm_config_cache` and `npm_config_userconfig`, where npm keeps its downloads and your settings if not in `~/.npm` and `~/.npmrc`; `ARIADNE_RECORDS`, another file for the list of backups; on Linux `XDG_STATE_HOME`, the folder for that list; and in tests `ARIADNE_SHOTS`, a folder for screenshots, and `ARIADNE_MANY` and `ARIADNE_CHANCE`, how many files and folders of odd shapes are made. The reasons behind the design are in [docs/decisions.md](docs/decisions.md).

## License

PolyForm Strict 1.0.0, see [LICENSE](LICENSE). You may read it and run it for noncommercial purposes; you may not distribute it, change it or build new works on it. Issues are welcome; pull requests from outside are not taken. The font and the Backup Bouncer cases have licences of their own, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
