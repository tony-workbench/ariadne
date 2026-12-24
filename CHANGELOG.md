# Changelog

All notable changes to this project are written here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [0.2.0] - 2026-12-24

### Added

- Check a folder of your own: Ariadne looks at it, says what could not be given back, packs it, and proves the backup with a trial restore. The original is only read.
- A page for it that opens with a double-click (`Ariadne.zip`), and `python3 -m ariadne back-up` for scripts.
- Extended attributes, Finder tags, resource forks, download marks, access lists, hidden and locked marks, created dates, empty folders, links, inner hard links and Git history are kept and compared after every trial restore.
- How much deleting a folder frees, in the list, before the work and after it, all from one calculation that a test compares with real deleting.
- Both places can be shown in the Finder at the end.
- Photos, films and music, which are packed already, go into the backup as they are. On one Mac a folder of 1.2 GB took 32 to 35 seconds instead of 100, with the same checks.
- Folders whose backup is larger than 2 GB. Until now such a backup was refused as damaged by its own test.
- Each step shows how far it is in percent, as one figure for the whole step that only goes up. Many small files and files with several names count as the work they are.
- A busy Mac is waited for. When macOS takes long to say which files are open, the page says that it still waits, and Stop works. Only when nothing moves for two minutes Ariadne gives up, and then it makes no backup.
- What is said of a folder and its backup is said of the moment of the last look at both, and that time is shown. Whatever macOS has to be asked for comes before it.
- A folder with more files than a backup can hold is refused before anything is packed.
- A file that is still in iCloud is named as the Finder shows it.
- "Backed up" is said only with the time of a comparison just made, of the folder and of the backup. Only what the Finder really wrote itself is no change. The list of backups is kept for the next start.
- While another window is in front, the page claims nothing and offers to check again.
- "Your backups": every backup with its date, its disk and what Ariadne finds of the original, with "Bring it back". Those whose folder is gone come first. When the two were compared for the list and nothing changed since, it says the same as the list, with the same time. It says "not found", never "deleted", and whether something else is at the place now. A backup file that changed since its test is marked. The page says where the list is kept and can clear it.
- Before a folder is brought back: where it goes, and how much room it needs and there is. Another place can be chosen.
- When the newest backup of a folder cannot be used, the page says that other tested ones are here and shows them. A backup that was only moved, or is in the Trash, is called that, and the folder does not count as backed up. `test-again` ends with 1 for a backup in the Trash, and no backup is made there.
- The end of each backup holds a fingerprint of all bytes before it. A test flips every single bit of five small backups in turn, and each one is refused.
- "Test a backup again" for any backup made by Ariadne, against its own list and against the original, and "Bring a backup back" into a new folder with everything it holds. Both also as commands: `test-again` and `bring-back`.
- The test reads the backup from the disk itself, after making sure that nothing of it is left in memory. When that cannot be done, the page says so and asks to connect the disk again and test once more. The same for a backup tested later and for a folder brought back.
- What comes back larger than it is now is said: files with empty stretches, files that macOS keeps compressed, and duplicates that share their data.
- A list of everything macOS keeps for a file, and what becomes of each when it is back (`docs/decisions.md`). A test reads each one. How many documents have older versions, which stay with macOS, is said before the backup, after it, and beside "Can come back".
- A disk that holds no file as large as the backup, such as a FAT32 stick, is named before anything is packed. A disk that is pulled out is named too.
- Folders further down that can come back are named with their path and size.
- Photo libraries whose full-size photos may be only in iCloud, and other libraries that hold only a part, are named in the list, before the backup and beside the result, and no step then leads to deleting.
- A folder on ExFAT, FAT32 or the older Mac format can be backed up; that it cannot be brought back to that disk is said before and after. A disk chosen for the test is tried at once.
- A Stop button at every step, and how far the work is.
- A website that really packs, removes, unpacks and compares a sample folder with your own note in it.
- Facts about each folder, and "Can come back" only when every part of it is compared or named as lost: `node_modules`, compared with the downloads npm keeps, and a folder unpacked from the zip next to it. The rule lists the cases in which the tool is known to make the same again. Then npm, or `ditto` and `unzip`, really make it, held in a temporary folder without a network, and only when the outcome is the same is it said. The list does not wait for that.
- A benchmark of 1010 made-up folders (`bench/`) and 13 cases from Backup Bouncer.
- Large files that lie beside the folders are named with their size.
- PolyForm Strict 1.0.0 licence (LICENSE), the owner's choice, and third-party notices.

### Changed

- Backups are ordinary zip files with dates that other tools read correctly in summer and winter.
- The space to be freed is given as "at least" and leaves out data shared with other files.
- The room needed is shown before packing, and the trial restore can run on another disk.

### Removed

- The sample folder that only the program itself could make, delete and bring back.
- Guessing what a folder is, by rules or by a model: it failed on folders it had not seen.
- "Can come back" for a `__pycache__`: two sealed sets in a row found names that Python treats in its own way, and such a folder holds next to nothing.
- Code and settings for outside services.

### Fixed

- Two backups with one name, made at the same time into one place, cannot overwrite or take each other's file, nor any other file that appears at the name.
- Closing the window, Ctrl-C and a shutdown clear the test copy and the unfinished backup; after a power cut the next start does it.
- A disk image or a second volume on the same disk is no longer called another disk, and the room needed counts blocks, names and extra data.
- What a page shows when a button is clicked is what is used, also after a stop in between.
- Names whose accents are stored apart, as many Mac programs write them, are kept instead of refused.
- A reason that holds for many files is given once, with their number.
- A second tab can no longer change which folder is backed up.
- A group that the account cannot give a file is refused at the check, with the reason.
- Folders nested hundreds deep, and lists of more than 200 folders.
- Errors of a disk, a folder that may not be read and a port in use are told in words, and another place is always offered.
- "Backed up" no longer stays on a folder or a backup that has changed since.
- A program that changes a file through memory leaves the dates as they are until it lets go. While one can write into a folder, neither "Backed up" nor "Can come back" is said.
- "Can come back" is not said below a folder whose access list hands rules down to what is made in it.
- "Can come back" from a zip is said only when every program would unpack it whole: its headers are compared with its index, and nothing may lie between.
- "Can come back" is no longer said of a file whose permissions differ from what the zip or the package says, for example a script made an ordinary file, nor when a tag is only in the zip or a link to a program is missing.
- A file whose content is closed to the account, while its attributes can be read, is named at the first look and not only when the backup is made.
- A file with two names is counted once in every list.
- A damaged backup that names another way of packing is refused like any other damage.
- A file that is all holes is no longer taken for a cloud file.

### Security

- The local server checks the address, the origin, a token, the type and the size of every request that changes something. The token is given once, for a secret in the address that Ariadne opens, and is needed for reading too.
- A backup can be read by its owner only.
- A zip that would fill the memory, and a pipe in place of a list, are not opened.
- Control codes in file names do not reach the terminal.

## [0.1.0] - 2026-12-13

### Added

- Removal of a generated sample folder, only after its backup was unpacked into an empty folder and every file compared.
- One approval for one backup of one folder, valid for five minutes.
- Bringing the folder back offline, as a new copy.
- A damaged backup, and a missing yes, are refused.

### Security

- Links, special files, extended attributes, other disks inside the folder and unknown folders were refused before anything was packed.
