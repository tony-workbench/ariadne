# Design decisions

| Decision | Why |
|---|---|
| The original is never deleted | Deleting is the one step that cannot be taken back. The program does not even contain it: a test follows every call it can reach, and another runs it while macOS forbids all writing to the folder. |
| Python 3.9+ standard library only | Nothing to install besides Python, nothing to lock or fetch. |
| Tried on macOS 26 and 27, on Apple silicon | On 27 with real folders and disks and with all tests, on 26 only with the tests, in a virtual machine of GitHub. Older versions and Macs with Intel were not tried. Where macOS does not answer as expected, Ariadne refuses, says nothing, or calls two disks one. In a virtual machine it can be unable to tell which disk a folder is on, and then says that the backup is on the same disk. |
| A backup on the same disk is never shown as a plain "Backed up" | One broken disk takes both, and somebody deletes by that word. |
| Whatever goes wrong while a backup is read is a failed test, except an error of the disk | A damaged zip can name places that are not in it, and the system reports that like a broken disk. Such places are checked first, so a full or missing disk is still called by its name. |
| Prove the backup by restoring it, not by its checksums | A zip can be intact and still not give the folder back as it was. |
| Refuse what would be lost, instead of warning | A tag or an access list that vanishes is found out about much later. A check that cannot be made counts as a refusal. |
| An ordinary zip, with a second entry for what a Mac keeps beside a file | It opens anywhere, and `ditto` understands the second entry. What a zip has no place for is listed inside and put back by Ariadne. |
| Every date is written in universal time, in two forms | `ditto` reads only the older one. Without it, summer dates come back an hour off in winter. |
| `com.apple.provenance` is ignored | macOS writes it by itself on most new files, restored ones included, and not on every Mac. |
| A hidden name with an id of its own until the test has passed | Nobody takes an interrupted run for a backup, and two runs at once cannot mix. A lock shows whether it is still in use; what a power cut left is cleared the next time. |
| The backup gets its name in a step that never replaces anything | Another program may put a file there at the last moment. |
| Only this account can read the backup | The folder may be private, and a zip does not know that. |
| "Another disk" means another physical disk; not being able to tell counts as the same | A disk image or a second volume breaks together with the disk it is on. |
| Closing the window waits until the copies are cleared | The test copy is the whole folder, readable, in a place nobody looks at. |
| A group the account is not in is refused | A copy could not get it back, and that should be said before the packing, not after. |
| A fingerprint of all bytes at the end of the zip | Comparing contents misses a changed date or permission that only unzip or ditto reads. Now any change is found. The headers are also compared with the list, which covers backups made before the fingerprint |
| "Not found on this disk", never "deleted" | A folder that is not at its place may be on another disk. Only what was just looked at is said, and a folder of the same name is told apart by its file number and birth time |
| "Frees at least", from the size only the folder itself uses | Clones share their data, sparse files have holes and snapshots keep deleted data for a while. The folder's size would promise too much. |
| It was also tried through its own page with a real external ExFAT disk, which has no permissions, tags or links of its own | The backup is one zip file, so the disk it lies on takes nothing away. The folder came back the same in every entry, and the backup with one bit changed was refused. Both buttons that show a file in the Finder were tried on a Mac as well. |
| Before a backup is tested, it is taken out of the computer's memory, and the system is asked whether none of it is left | What was just written is still in memory, and reading it proves nothing about the disk: a disk image with one changed bit passed the test that way. Telling macOS not to keep a file (`F_NOCACHE`) is not enough, as pages that are there are still used. `msync` with `MS_INVALIDATE` gives them up, on Linux `posix_fadvise`, and `mincore` counts what is left. Only at none does the test begin. A copy that is brought back is read in the same way before it is compared. That goes for resource forks too. APFS lets no program take other attributes out of memory: up to 3,804 bytes are in its tables, which it checks itself, and with a larger one the page says that the copy could not be read back from the disk and to keep the backup. |
| When the memory cannot be emptied, there is no "The backup works" | The page asks to connect the disk again and to test once more, and the list does not call the folder backed up until then. That can happen on network disks and in a temporary folder that is only memory. |
| An older note lends nothing to a new result | Everything the page says after a test comes from that test, or is looked up then. If the last test could only read from memory, that counts, also when the one before was better. |
| What is not promised about disks | The small memory inside a drive cannot be looked behind; the drive is told to empty it after writing. Names, dates and permissions of a copy are compared as the system gives them, also from memory. When a window comes to the front again, folder and backup are compared as programs see them, so that is not a new test of the disk. |
| Files with empty stretches, compressed ones and duplicates that share data come back full | The zip and the copy hold every byte. The room for test and return is counted at full size, and the result says how much more that is. |
| A disk is asked for its largest file before anything is packed | A backup is one file, and FAT32, the format of many USB sticks, ends just below 4 GB. The packing would fail half way. |
| A file that hardly shrinks is stored as it is | Packing photos and films again took four fifths of the time and saved nothing: 1.2 GB took 100 and 101 seconds before, 32 and 35 after, measured on one busy Mac. The start, the middle and the end of each file are packed on trial, 64 KB each; one that saves 2 percent anywhere there is packed. Every check stays, as they all go over what is in the file, not over how it is packed. |
| The test needs APFS, or a disk that keeps the same things | Only there can the folder be given back whole and compared. ExFAT will do for the backup, not for the test. A disk is tried when it is chosen, with small files in a hidden folder that is cleared again, so nobody has to know the names of formats. |
| A folder on ExFAT, FAT32 or the older Mac format can be backed up, but not brought back to that disk | Such a disk cannot hold tags, permissions or exact times as APFS does, so what came back there could not be compared. macOS is asked for the format, and nothing is written to the disk of the original. The page says it before the backup and beside the result. |
| When a disk is pulled out, that is said, by its name | The system only reports some error. Whether each disk is still there is looked up then. |
| The website's "Repair the backup" packs the folder again and tests the result | A broken zip cannot be mended, only replaced. |
| Cloud downloads are switched off for the whole process | Looking at a folder must not fill the disk. |
| "Can come back" only when each file is accounted for, in two exact cases | A wrong "can come back" costs somebody a file. Missing one costs some room for a backup. |
| Everything else gets facts and no verdict | Five sets of unseen folders showed that guessing what a folder is does not hold up, see below. |
| For npm, every file is compared with npm's own download of its package | npm keeps no list of single files, but it keeps the archives it downloaded, under the sha512 that the lock file names. Dates were used before, and missed a file added during the installation, see below. |
| What hangs on a file counts like its content | Tags, comments, other attributes, access lists, flags, another group or other permissions do not come back with a new installation. Only a named list is ignored: what macOS adds by itself (`SYSTEM_MARKS` and `SYSTEM_FLAGS` in `ariadne/meta.py`). Permissions have to be those that npm gives under this account's settings, or exactly those that the zip says. |
| Of what npm does itself, only the exact form is accepted | The links in `.bin`, its own list, `.gitignore` under the name `.npmignore`, and the line end on the first line of a program. Whatever an install script made or changed is in no archive, so such a folder gets no verdict. |
| npm's cache is only read, and npm runs only on copies | Run on the cache itself it could go online or tidy up. A download that is gone means "cannot tell". An archive is unpacked in memory piece by piece and no further than the folder is large, and names from it are only compared, never opened. For 800 packages with 40,000 files, 224 MB, this took 12 to 17 seconds on a busy Mac; the page shows how far it is and can be stopped. |
| No `__pycache__` any more | Two sealed sets in a row, `blind-12` and `blind-13`, found names that Python treats in a way of its own, and Ariadne said "Can come back" of folders that no import brings back. Such a folder usually holds next to nothing, so nobody frees a Mac with it, and a wrong answer is still a wrong answer. It is listed and backed up like any other folder. |
| No virtual environments, build folders, caches or installers among the cases | People keep passwords in an environment's `activate` file and their own things in build folders. Nobody can tell from an installer whether it can still be downloaded. |
| No model | It made the guesses worse, and it would be one more thing to trust and one more key to keep. |
| No path from the page is ever used | The folder is chosen in the system's own window. The page repeats what it shows, and the server only compares that with what it is about to use. |
| The address in the browser opens the page once | Any program on the computer could ask the server otherwise, also to read the names. Return in Ariadne's window makes a new address. |
| What was chosen is stored only in the view that shows it | A stop brings back the old view, and with it the old choice. Two stores could differ. |
| "Show in Finder" is `open -R` on the backup and the original only | It selects a file and never opens one. |
| Folders further down are compared with archives up to 2 GB for one list | A list should not take minutes. A folder that is not reached is not named. |
| Each answer names the view it belongs to | A second tab with an older view could otherwise start a backup of another folder. |
| "Backed up" is shown only with a comparison just made, else "Checking" or what has changed | A mark that ages is worse than none: somebody deletes by it, and the photo added since is the only copy. Coming back to the window counts as a new showing. |
| Such a comparison leaves out the dates of folders and what the Finder writes by itself | Opening the folder in the Finder would otherwise look like a change, and people would stop reading the warning. The proof of a new backup leaves nothing out. |
| The list of backups survives a restart, but proves nothing | It says only where to look. Each entry is compared again before anything is said. It names folders, so only its owner can read it. |
| "Deleted" is said only of a folder that is really gone | A stick that is not plugged in, a new name for the folder around it, a move or the Trash look the same at first. Ariadne notes the disk and the number of each folder, and asks for those. |
| The date of a backup is inside it | The list of its files carries the time of packing, so a copy on another disk still says from when it is. |
| Bringing back goes into a new folder beside others, under a name that is free | It is unpacked under a hidden name, compared, and named in a step that never replaces anything. |
| A backup is not trusted because Ariadne made it | Its list is checked field by field before anything is unpacked: names that climb out, two for one place, sizes beyond the zip or the disk. |
| "Your backups" compares nothing itself, but repeats the last comparison | Reading every backup again to show a list could take hours. When the list or a result page has compared a folder with its backup, the page shows that result with its time. First it asks anew whether a program has either open for writing, and warns if so or if nobody can tell. Then it looks whether the system has noted a change of the folder or the backup since just before that comparison, and says so. That something was open, or that the backup could not be found or read, is not repeated from then: the page says "not compared". So it does of every backup that was not compared since Ariadne was started. |
| Room and place are said before a folder comes back | Unpacking can fill a disk. Only the list inside the backup is read for it; its bytes are tested when it is brought back. |
| Older backups are only named | When the newest cannot be used, the page says how many other tested ones are here and leads to them. Whether they fit the folder was not compared, so nothing is called backed up for them. |
| One way back for all | The test of a new backup, "Test a backup again" and "Bring it back" run the same function on the finished file. A limit on how well the list packs once stood in the last two only: 500 empty files gave "The backup works", and the backup was refused later. `tests/test_shapes.py` makes folders of odd shapes and sends each through all three. |
| The list in a backup may be only as long as its entries allow | A small hostile zip could otherwise fill the memory. Each line also has to have the form that Ariadne writes, before it is taken apart. |
| Nothing is claimed while another window is in front | With the Finder beside it a photo can be added unseen. The page then only offers to check again. |
| What is unpacked from a downloaded backup gets the download mark too | As with every program that unpacks. macOS then asks before it opens a program from it. |
| A zip counts as proof only when its headers say what its index says, with nothing in between | Unzip programs read one or the other. Where they differ, one program brings back something else. |
| Large single files are named, without a button | They often take most of the room. Backing up is made for folders: put such a file into one. |
| One folder at a time | Several in a row need one room calculation over all and a result page for each that failed. That is a second program. |
| When the backup is broken, the website's delete button stays in its place, grey, and says "Delete refused" | Nothing on the page jumps, and a click on it does nothing. |
| The download is one file: a few lines of shell, then the program as a zip | It starts with a double-click and has no parts that can get lost. Signing it needs a paid Apple account. |

## What can differ when a folder is back

This goes through all that macOS keeps for a file or folder, by the names of its call `getattrlist`. `tests/test_what_differs.py` reads each one on an original and on what came back, on APFS, and compares the answer with this table.

| macOS calls it | What it is | When it is back |
|---|---|---|
| `CMN_NAME`, `CMN_OBJTYPE`, `CMN_CRTIME`, `CMN_MODTIME`, `CMN_FNDRINFO`, `CMN_OWNERID`, `CMN_GRPID`, `CMN_ACCESSMASK`, `CMN_USERACCESS`, `CMN_UUID`, `CMN_GRPUUID` | Name, kind, created and changed dates, the Finder's marks, owner, group, permissions | **Kept** |
| `CMN_EXTENDED_SECURITY` | Access list. One without a single entry, as `chmod -a#` can leave it, rules nothing and is not made again | **Kept, unless empty** |
| `FILE_TOTALSIZE`, `FILE_DATALENGTH`, `FILE_RSRCLENGTH`, `FILE_LINKCOUNT`, `DIR_LINKCOUNT`, `DIR_ENTRYCOUNT`, `DIR_DATALENGTH` | Size of the contents and of the resource fork, second names, number of entries | **Kept** |
| `CMN_FLAGS` | Hidden, locked and other marks. One of them says that macOS keeps the file compressed, which it then does not | **Kept, compression announced** |
| `CMN_ADDEDTIME` | "Date Added" | **New, said on the page**. macOS sets it itself |
| `FILE_ALLOCSIZE`, `FILE_DATAALLOCSIZE`, `CMNEXT_PRIVATESIZE`, `CMNEXT_CLONE_REFCNT`, `CMNEXT_EXT_FLAGS` | The room it takes: empty stretches, compression, and data shared with a duplicate made in the Finder | **Announced**. Each file comes back at its full size; the result says how much more that is, and the room for it is counted |
| `CMN_OBJID`, `CMN_OBJPERMANENTID`, `CMN_PAROBJID`, `CMN_FILEID`, `CMN_PARENTID`, `CMNEXT_LINKID`, `CMNEXT_CLONEID`, `CMN_DOCUMENT_ID`, `CMN_FULLPATH`, `CMNEXT_RELPATH`, `CMNEXT_NOFIRMLINKPATH` | The disk's own numbers for it, and its path | **New by nature** |
| `CMN_CHGTIME`, `CMN_GEN_COUNT`, `CMN_ACCTIME` | When and how often the disk wrote anything about it, and when it was last read. The "last opened" of the Finder is another date, in an attribute, and is kept | **New by nature** |
| `CMN_DEVID`, `CMN_FSID`, `CMN_OBJTAG`, `CMNEXT_REALDEVID`, `CMNEXT_REALFSID`, `FILE_IOBLOCKSIZE`, `DIR_IOBLOCKSIZE`, `FILE_RSRCALLOCSIZE`, `DIR_ALLOCSIZE`, `DIR_MOUNTSTATUS`, `FILE_DEVTYPE`, `CMN_DATA_PROTECT_FLAGS` | Which disk it is on, the size of its blocks, and how the disk encrypts | **Of the disk** it is brought back to |
| `CMN_SCRIPT`, `CMN_BKUPTIME`, `CMNEXT_RECURSIVE_GENCOUNT`, `CMNEXT_ATTRIBUTION_TAG`, `FILE_CLUMPSIZE`, `FILE_FILETYPE`, `FILE_FORKCOUNT`, `FILE_FORKLIST`, `FILE_DATAEXTENTS`, `FILE_RSRCEXTENTS`, `FORK_TOTALSIZE`, `FORK_ALLOCSIZE` | Left from older systems, or not set. A date set as "backed up" is not stored by APFS | **Not in use** |

The order in which a disk lists names is the disk's own; the Finder sorts by itself. What is refused is in the README.

And this is what the Finder and macOS know about a folder besides. What says "tried" is tried by the same test.

| What | Where macOS keeps it | When it is back |
|---|---|---|
| Older versions of a document (File > Revert To > Browse All Versions) | In a store of its own on the same disk, which only the system can read | **Lost, said on the page**. Tried. Before the backup and on the result, the page says how many documents have some. The list says it beside "Can come back". macOS is asked for it by `NSFileVersion`, and only about files with the mark it sets on them; without an answer in a minute the page says it in general |
| Tags, "last opened", the program chosen under "Open with", "left out of Time Machine", download marks | Extended attributes of each file | **Kept**. Tried, as every extended attribute; only `com.apple.provenance` is written by macOS itself |
| Finder comments | In an attribute, and in the `.DS_Store` of the folder around it | **Kept** for everything in the folder. Of the folder itself only the attribute is kept, which Spotlight reads |
| Window view, icon places and background of a folder | In its own `.DS_Store` | **Kept**. Tried. The place of the folder's own icon is in the folder around it and is not in the backup |
| Own icons | A file named `Icon` with a resource fork, and a mark | **Kept**. Tried |
| Access lists | With each file | **Kept**. In the table above |
| Dock, sidebar, aliases, recent documents | In the settings of each program, as a bookmark: path and number on the disk | **Outside the folder**. Tried: they work again when the folder is back at the same place with the same name, otherwise not |
| Spotlight | In an index on the disk | **Outside the folder**. macOS builds it anew from the files |
| iCloud: sharing, links, versions on the web | At Apple | **Outside the folder**. Files that are only there are refused. A folder that is put back into iCloud Drive is a new one there, and is not shared |
| Earlier backups in Time Machine, snapshots | On that disk | **Outside the folder**. Deleting the original does not change what is there already |
| Shared folders, folder actions, the permission of a program to look into a folder | In the settings of macOS, by path | **Outside the folder** |

macOS says how many files are whole duplicates of each other. Of a duplicate that was changed since, it only says that some of its data may be shared. So data that is shared inside a folder is freed for sure only when no changed duplicate elsewhere uses it, and nobody can tell that without reading every file on the disk. The page names the smallest and the largest amount, and the reason in the details. The list, the plan and the result get their numbers from one place, `ariadne/shared.py`, and a test compares each with what a real delete frees.

## Libraries that hold only a part

Every file in a photo library can be packed and compared exactly, and the full-size photos may still be missing: with "Optimize Mac Storage", Photos keeps them only in iCloud. So Ariadne looks for libraries that may hold only a part, by their names and by files in them, and says it in the list, before the backup and beside the result. Then it does not say that the folder "can be kept whole" or that the backup "works", and no button leads to the original.

| What | How it is known | What is said |
|---|---|---|
| `.photoslibrary` | Two ways. The library's own list, `database/Photos.sqlite`, names a file below `originals` for each photo; one that is not there is missing. And a small version in `resources/derivatives` without an original of the same name. Both can only show that some are missing, so the page says "at least" | How many are missing. That all are there, only when the list names some, each of them lies there, and Photos has no entries waiting beside its list (`Photos.sqlite-wal`). Otherwise that Ariadne cannot tell |
| `.photolibrary`, `.aplibrary` | The name | It may only point to photos in other folders |
| `.musiclibrary`, `.tvlibrary`, `.itl` | The name | It is the list, not the music or the films |
| `.fcpbundle` | The name | It may use films from other folders; consolidate it first |
| `.lrcat`, `.lrlibrary` | The name | The catalogue has no photos; the other may keep originals only with Adobe |
| Mail, Messages | `MailData`, `chat.db` | Some letters, messages and attachments may be only on the server |
| `.gdoc`, `.gsheet` and the like | The name | These files are links to documents on the web |
| Files that iCloud Drive, Dropbox, OneDrive, Google Drive or an Obsidian vault in one of them keeps only online | The mark that macOS sets on such a file, and up to macOS 13 a small file `.name.icloud` in its place | Refused: download them first |

The photo library's list is opened as a file that never changes, so nothing is written beside it, and of its content only numbers are used. The names of its tables come from public descriptions, not from Apple. A list that cannot be read in this way is "cannot tell", never "all there".

## What a folder consists of

"Can come back" is said when each part of a folder is compared or named as lost. A part that is neither, or that cannot be looked at, ends it.

| Part | `node_modules` | Unpacked zip |
|---|---|---|
| Whole content of each file | With the file in npm's download, whose sha512 is the one in the lock file. One change that npm makes itself is allowed: `.gitignore` becomes `.npmignore` | With the file in the zip, whose headers and index have to agree |
| npm's own list in the folder | Written the way npm writes it, with nothing twice or between the lines; name, version and every word about each package as in the lock file | |
| Which files there are | All packages of the lock file, all of each download, and no other | All are in the zip; more may be in there |
| Folders, also empty ones | Only those in the downloads, those their files lie in, and `.bin` where a package has a program | Those listed in the zip and those its files lie in |
| Links | In `.bin` only, with the name and target that the package lists. npm makes no others. A missing one ends it, and so does a name that two packages want | None |
| Order of packages and versions | As in the lock file. `package.json` asks for the same as when it was written, and leads to each package: npm brings back nothing that nobody asks for | |
| Settings beside it | Anything that is not known to change nothing ends it, see below. Of the settings for npm only the names are looked at | The zip itself is a file, not a link |
| Permissions | Those npm gives under this account's settings | Exactly those the zip says of each file and folder, as `unzip` and `ditto` make them. Where it says nothing, those of a new file |
| Owner and group | As the folder around it gives them | The same |
| Flags, access lists, attributes, tags, comments | None, apart from those that macOS sets by itself | The same, also in the side files (`._name`) of the zip |
| Second names (hard links), pipes, devices | None | None |
| Dates: changed, created, added | Lost, and the sentence says so | The same: many programs do not take them from the zip |
| Download marks, where it came from, last used | Lost, and the sentence says so | The same |
| The Finder's own `.DS_Store`, an empty `.localized` | Lost, and the sentence names it | The same |

All of this is looked at once more at the end, with what lies beside the folder: each path, its number on the disk, its size and the two times that the system notes. The second of these no program can set back. Any difference ends the verdict, since somebody may work in the folder meanwhile.

Two more things end it, before the trial, after it and each time the list is shown:

- **A program can still write into it.** A program can change a file through memory (`mmap`). Others read the new content at once, but the system notes the time only when the program lets go of the file. So no file in the folder, and none that it is made from, may be open for writing or mapped into memory by a program of this account. A program that has a file open only for reading, or a window or terminal that stands in the folder, does not matter. A file mapped only for reading does end the verdict: macOS does not tell the two kinds of mapping apart here. macOS is asked by `lsof`. When that fails, ends with an error or gives no answer, nothing is said, and it is not asked again for a minute. A busy Mac can take minutes for it, and Ariadne waits as long as `lsof` still works: as long as it uses the processor, reads from the disk or says something. It gives up when none of that moved for two minutes, or after half an hour. Then a backup is refused and a "Can come back" is missing; half an answer is never used.
  **A small gap stays.** Between this question and the last look at the folder lie about 0.2 seconds, more for a large folder, and as long as `lsof` needs on a busy Mac. A program that begins to change a file through memory just then, and still holds it, is not seen. In a test with writes at random times that happened in 6 of 84. When the list is made again, macOS is asked once for all folders that were proven before, and then each is looked at, so there it is as long as these looks take. As soon as a folder has to be proven anew, that answer is thrown away, whatever the proof needs, and the next folder asks again. A new trial, a backup and "Backed up" in the list each ask anew. The page of all backups asks once and then looks at each. macOS offers no way to close the gap. The same holds for "Backed up" and "The backup works". A new backup is still open in Ariadne itself when it gets its name, so a program that has mapped that very file and holds on to it is not seen either; one that let go is.
- **A folder above hands rules down.** When an access list of any folder above, up to the disk, has a rule for what is made in it later (`file_inherit`, `directory_inherit`), all that a tool makes there would get that rule. The folder as it is does not have it, or has it, which ends the verdict too.

### When a tool makes it again, here and today

That a folder equals what a list names is not enough: the tool also has to do its work here, today, and in the usual way. So it does it, see [the trial](#the-trial), and first the folder has to be one of the plain cases below. This is no list of exceptions. These are the only cases in which "Can come back" is said, and about everything else Ariadne says nothing. That costs folders that would come back, which harms nobody.

`node_modules`, by `npm ci`:

- **npm.** The `npm` and `node` found first are used, and npm is version 10.9. There is no setting that is not known to change nothing: not in the account's `.npmrc`, npm's own or one for all accounts, not in an `.npmrc` of the project, not in a variable `npm_config_*`, `NODE_ENV`, `NODE_OPTIONS`, `PREFIX` or `DESTDIR`.
- **The project.** Next to the folder there is no `yarn.lock`, `npm-shrinkwrap.json` or `binding.gyp`, and no `package.json` further up has `workspaces`. `package.json` has a name, says about itself only what is known not to matter, and asks for packages under `dependencies` and `devDependencies` alone. So no `overrides`, `workspaces`, `optionalDependencies`, `peerDependencies` or `devEngines` of its own, and no script that npm runs when it installs.
- **The lists.** The lock file has version 2 or 3, and `package.json` asks for the same as when it was written. npm's own list in the folder names every package of the lock file, not one less, with the same words in the same order, written the way npm writes it.
- **Each package** comes from npm's registry under its own name and version, with a sha512. It depends on no system (`os`, `cpu`, `libc`), is not optional, brings no packages of its own, is no link and no other name for a package, and does nothing when it is installed: no install script, no `binding.gyp`. Its own `package.json` says the same about versions, needs and programs as the lock file.
- **Who needs what.** Every package is asked for. Every one that is asked for is there, in a version that fits, also what a package expects beside it (`peerDependencies`), unless it says that this may be missing. Versions are asked for in a usual way: `1.2.3`, `^`, `~`, `<`, `>`, `=`, `x`, `||`. What the list marks as "for development" or "peer" is that.
- **The files.** npm's cache holds the download of each package, with that sha512. Every file, folder and link is one that npm makes from these, byte for byte and with its permissions, and none is missing. No two packages want the same name for a program, and no program has a Windows line end in its first line, which npm would change.

A folder from a zip, by `ditto` or `unzip`:

- **The zip** lies next to the folder under the same name, with `.zip` in small or capital letters, and is the only one. It is not encrypted, not split and not in the form for more than 4 GB, its headers say what its index says, in the same order, and nothing lies between or behind.
- **The names** in it are plain ASCII or marked as UTF-8, without `;`, `\` or control characters. No two are for one place, also not in capitals or with an accent written in another way.
- **Each entry** is an ordinary file or folder, stored or deflated, with a date that exists, and a folder comes before what lies in it. `._name` files are only under `__MACOSX`, and hold nothing but what macOS notes by itself.
- **The folder** holds only files and folders that are in the zip, byte for byte and with the permissions the zip says, and none named `._name` or `__MACOSX`. So `ditto` and `unzip` both make the same.

### The trial

A rule about what a tool does can be wrong about the tool, and twice it was. So what passes the rule is only a candidate, and the tool has the last word. In a temporary folder of Ariadne's own:

- **A zip** is unpacked by `ditto` and, apart from that, by `unzip`. Both have to give the folder.
- **npm** runs `npm ci --offline --ignore-scripts --no-audit --no-fund` with copies of the two lists and of just the downloads they name, and a home, a cache, settings and logs of its own.

What comes out is compared with the folder by the records that a backup is compared by: names, whole contents, folders, links, permissions, flags, access lists and attributes. Only what the sentence names as lost is left out. Anything else than equal, or a tool that is not content, and nothing is said.

A tool is given up when it does nothing for two minutes, after half an hour in any case, and when it fills the disk. The tool is held in by `sandbox-exec` of macOS: it can write only in the temporary folder, reach no network, ask no service of the system and start no other program. The third matters since such a service would write settings for it, elsewhere. It is given none of the person's variables. In npm's cache Ariadne only reads, and does not even change when a file was last opened. Where macOS cannot hold a tool in, and on Linux, there is no trial, so "Can come back" is never said there. A folder of more than 4 GB gets no trial, and at least 2 GB stay free on the disk of the temporary folder. It is cleared at the end, also after an error or a stop, and what a power cut leaves is cleared the next time. When Ariadne itself is killed, the tool ends with it, and its folder is cleared before the next trial.

The list of folders does not wait. It is there at once, and a folder that may be one of the two cases says that it is being checked until its trial is through; any click takes the place of the trials. Of 184 folders 34 were such cases: all trials were through after 51 seconds, on a busy Mac, and a second look, with nothing changed, took one; the trial of 800 packages with 40,000 files took 69 seconds before macOS was also asked which files are open, which takes a quarter of a second each time. A verdict is kept while the program runs, together with how everything stood that was looked at for it, and each time the list is shown all of that is looked at again. One date or number that changed, and there is a new trial.

For a package from git, npm starts `git` in spite of `--offline`, and `ssh`, which writes into the home of the account. The rule gives such a folder no trial. A test sends one there all the same: nothing is started, nothing is reached and the home stays as it was; without the protection, with stand-ins for `git` and `ssh`, all three happen.

`tests/test_trial.py` watches each of these promises, and where one rests on a protection it takes that away and sees the thing happen. `tests/test_real_tools.py` lets the real tools say whether this is right: npm (without a network), `ditto` and `unzip` make more than 100 folders of these and other kinds, then make each again in its place, and the two are compared. Where Ariadne says "Can come back", they have to be equal. `tests/test_near_misses.py` changes one thing at a time in a folder of each kind, about 150 in all, and each has to end the verdict by the rule alone, without a trial.

## The sets of near misses

Nine sets, each written by a separate AI agent that had not seen the code, and each opened once after the program was finished. Three of the first four found gaps, the next two none, the two after them three each, and the last one none. Each was closed after it was found:

| Set | Can, and found | Cannot, but said to | Gap |
|---|---|---|---|
| `blind-6` | 15 of 15 | 2 of 45 | A person's file, added while npm was installing |
| `blind-7` | 8 of 8 | 1 of 32 | An access list that a person gave to a file. And a damaged backup that ended in an error of the system instead of a failed test |
| `blind-8` | 15 of 15 | 0 of 45 | None |
| `blind-9` | 20 of 20 | 3 of 60 | A `.DS_Store` that nothing brings back, passed over without a word |
| `blind-10` | 25 of 25 | 0 of 75 | None. A reader then found one that the set did not hold |
| `blind-11` | 25 of 25 | 0 of 75 | None. A reader then found four that the set did not hold |
| `blind-12` | 19 of 25 | 3 of 85 | Names that Python and npm take in another way, and a zip that `unzip` stumbles over |
| `blind-13` | 15 of 29 | 3 of 81 | Names that Python takes in another way, all three in a `__pycache__` |
| `blind-14` | 13 of 30 | 0 of 80 | None |

`blind-6` holds 60 folders, most of which look like one of the cases and are not. There were three then, the third was the `__pycache__` of Python. A separate AI agent wrote it from a description of the cases in ordinary words, and it was opened once, after the program was finished. All 15 folders that can come back were found. Two others were wrongly said to come back, `s6-30` and `s6-39`: in both, somebody's own file was added to a package within the two minutes that dates left open. The gap was known and written down, and the aim is 0, so dates were replaced by the comparison with npm's downloads. Since then it is 15 of 15 and none wrong, but the set is no longer unseen. The first answers are in `bench/result-blind-6.json`.

`blind-7` holds 40 more, written and used the same way after that change. All 8 that can come back were found, and one other was wrongly said to: in `s7-34` a person had given one file an access list of its own. Only contents were compared then. Now everything that hangs on a file or folder is looked at too, and it is 8 of 8 and none wrong. The first answers are in `bench/result-blind-7.json`. On the same set a damaged backup ended the benchmark with an error of the system instead of a failed test; nothing was accepted, and it is fixed.

`blind-8` holds 60 folders. Its first answers are in `bench/result-blind-8.json`. Since then the headers of a zip are compared too, and the result is the same.

`blind-9` holds 80 more. All 20 that can come back were found, and three others were wrongly said to: `n910`, `n946` and `n976`, an unpacked zip, a Python cache and a package folder with a `.DS_Store` in it. That name was passed over on purpose, but nothing said so, and the file was not looked at. Now it is left out only when it begins like one of the Finder's, and the sentence then names it among what does not come back. An empty `.localized` is named in the same way. The same rule decides what ends "Backed up": a file of somebody with one of these names does. In the set these files are filler, so they count like every file, and the three get no verdict. The change can only take the verdict away or make its sentence longer; a test shows that over all sets. It is 20 of 20 and none wrong now, which is no blind result. The first answers are in `bench/result-blind-9.json`, and `bench/blind-9.txt` says how the file was kept.

After `blind-9` a reader made 33 near misses, and four of them were wrongly said to come back: a private text behind the end of a `.pyc`, empty folders in an unpacked zip, a `.pyc` of a Python that nobody could compare, and changed dates that nothing said would be lost. Instead of four more rules there is now the table above. For the sets the benchmark really compiles the Python files and writes npm's lists as npm does; before, they were filler with the right head.

`blind-10` holds 100 folders. Its author saw only the written rule. The set was opened once, on the finished program. `bench/blind-10.txt` names the files that decide what can come back, as they were then. All 25 that can come back were found, and none of the 75 others was said to. No folder was changed, and none of 194 damaged backups was accepted. The answers for each folder are in `bench/result-blind-10.json`, written by a second run of the same program with the same totals. The set has no package folder with `overrides`, scripts of the project or settings for npm in the account; `tests/test_near_misses.py` tries those.

After `blind-10` a reader found one more that was wrongly said to come back: a script that may be started by the zip, and that a person had since made an ordinary file. Three ways of setting permissions were accepted, one of them without looking at what the zip says, because some programs unpack so. But then a program's work cannot be told from a person's change. The rule is stricter since: what the zip or npm's download says counts, exactly, and what another program might have made is no reason. By the same thought these end the verdict too: a zip that says 775 for a file that is 755, permissions noted by a system that has others, a tag or comment that only the zip has, a link to a program that is missing or that two packages want, and a program whose first line still has its Windows end. Each of these changes can only take a verdict away. It costs the folders that were unpacked by a program that passes over permissions, such as Python's `zipfile`, when they hold a program. All the older sets give the same answers as before, no true find in them was lost, and none is a blind result for the new rule.

`blind-11` is the blind result for it: 100 more folders, by an author who saw the written rule, the earlier sets and the program that builds the folders, but not the code, its tests or what the reader had found. The set was opened once, after the change. All 25 that can come back were found, and none of the 75 others was said to. No folder was changed, and none of 200 damaged backups was accepted. In 26 of the 75, something that hangs on a file or folder decides, such as permissions or a tag. `bench/blind-11.txt` says how the author checked the set and names the files that decided then. `bench/deciding.txt` names them as they are now, and a test compares it with the program. The answers of that run are in `bench/result-blind-11.json`.

After `blind-11` a reader found four more, with the real tools: packages installed with `--legacy-peer-deps`, with which `npm ci` stops; packages for another system; a package that does something when it is installed, which it had not been let; and a zip with old names, which `ditto` writes in another way and `unzip` does not take. All four are one mistake. The rule compared what is there with what the lists name, and took for granted that the tool would do it again. So it was turned round, into the section above. Of the 108 folders found before in the sets, 106 are still found; two Python caches with shortened files, `t070` and `e067`, are given up. None of these numbers is a blind result for the new rule.

`blind-12` is the blind result for the rule turned round, and it did not pass. Its author tried what npm, Python, `ditto` and `unzip` do and made 110 folders from that. Of the 25 that can come back 19 were found, and three of the 85 others were wrongly said to: `f025`, a `stat.py` whose name Python has loaded before anything else, so that no import takes the file; `f045`, a file whose name npm shortens because it begins like a disk of Windows; and `f103`, a zip from Windows with accents, marked as UTF-8, that `unzip` of macOS takes for something else. In `f052` the zip is called `.ZIP`, and the list of the folder above said nothing where the folder's own page said something. No folder was changed, and none of 220 damaged backups was accepted. The answers of that run are in `bench/result-blind-12.json`, and `bench/blind-12.txt` says how the author checked the set.

All three are a rule that was wrong about a tool, like the four before. A longer list would be wrong the next time, so now [the tool does it](#the-trial) before anything is said. Since then it is 22 of 25 and none wrong, no blind result. `f043`, `f047` and `f067` are not found: a package whose script does nothing that matters, a zip without permissions, and a package that was struck from the project by hand. In the sets before, the same 106 of 108 were found.

`blind-13` did not pass either. Its author had not seen the code and made 110 folders: 29 can come back, 81 cannot. None of the 62 near misses of npm and of zips was said to come back, so the trial held. But three of the others were: `g006`, `g090` and `g105`, each a `__pycache__` with a name that Python treats in its own way. For these files there was no trial of the whole, only a question to Python, and it was the second sealed set in a row that found such names. Such a folder usually holds next to nothing. So the whole case went out, instead of one more rule. No folder was changed, no loss went unnamed, and none of 220 damaged backups was accepted. The answers of that run are in `bench/result-blind-13.json`, and `bench/blind-13.txt` says how the author checked the set.

The sets keep their labels: a `__pycache__` that an import makes again still counts as one that can come back, and Ariadne no longer finds it. That is 42 of the 286 in all sets, and 7 of the 29 in `blind-13`.

Of the other 22 in `blind-13` the first run found 8, and the answers are the same now. The reasons for the 14, one by one, looked for in the program and with the real tools:

| Folder | Why nothing is said |
|---|---|
| `g003`, `g027`, `g049`, `g050`, `g101` | The set keeps its zips as text, and to make them fit, marks were set in the index that no packing program sets (`0xe100` beside the permissions), in some also the same extra field several times. Written again without these, all five are found |
| `g102` | The same extra field up to six times in one entry, for the same reason. Written again with one, it is found |
| `g026` | The same marks, and the index lists the files in another order than they lie in the zip. The rule asks for one order |
| `g002` | The zip says it was made on a system that Ariadne does not know (number 11), and repeats a field. With the usual number of Windows, `unzip` of macOS stops at the accents, and the trial says no |
| `g054` | The zip names a folder after the file in it. `ditto` and `unzip` do not always set the same permissions then |
| `g007` | The outer package brings the inner one in its own download. The rule leaves such packages out |
| `g013` | `latest` is no version that Ariadne can compare |
| `g029` | A `yarn.lock` lies beside the folder |
| `g057` | `package.json` has another name and version than the lock file says at its top |
| `g073` | The package names systems it is not for |

None of these is a fault of the program, so nothing was changed for them.

`blind-14` is the latest blind result, and it passed. Its author had not seen the code and made 110 folders: 30 can come back, 80 cannot. None of the 80 was said to come back, no folder was changed, no loss went unnamed, and none of 220 damaged backups was accepted. Found were 13 of the 30: 11 of 15 zips and 2 of 15 package folders. The answers are in `bench/result-blind-14.json`, and `bench/blind-14.txt` says how the author checked the set. After it the program changed in one direction only: two conditions for silence were added, [a program that can still write into the folder, and a folder above that hands rules down](#what-a-folder-consists-of), and the tool may no longer ask the services of the system. None of this can add a "Can come back". Over all fifteen sets the answers are the same as before, folder by folder.

### What is not found

The 17 of `blind-14` one by one. For the package folders the same projects were also made as a person makes them: npm 10.9 itself wrote the lock file and installed, without a network, in a folder with another name than the project.

| Folder | Why nothing is said | When npm wrote it |
|---|---|---|
| `k009`, `k012`, `k055`, `k077`, `k094`, `k095`, `k101` | The set stores it so: at the top of both lists the project is called `app`, and in `package.json` something else. npm writes the same name in all of them | Found |
| `k057` | The same. The token in `.npmrc` is no reason | Found |
| `k020` | The same, and a program whose name begins with `_`. The rule wants a letter or number first | Nothing |
| `k025` | The same, and a range that begins with a trial version, `>=5.0.0-beta.9`. Only a trial version asked for by its exact name is compared | Nothing |
| `k023` | A package made for one system | Nothing |
| `k063` | A package under another name | Nothing |
| `k097` | `peerDependencies` of the project itself | Nothing |
| `k035` | The set stores its zip as text, with marks that no packing program sets, as in `blind-13`. Without them it is found | |
| `k032` | Something lies behind the end of the zip | |
| `k054` | The zip names a folder after the file in it | |
| `k061` | The zip wants a file to run with the rights of its owner | |

So of the nine package folders that by its author the rule speaks about, seven get no answer only because of how they are stored, and two, `k020` and `k025`, get none in real life either. `k057` is a tenth that is found. Real projects get none more often than these numbers say. One package for one system ends it, and tools such as Vite and Jest bring one on a Mac, `fsevents`. So does a new version number: `npm version` changes `package.json` and the lock file but not npm's own list in the folder, so there is no verdict until the next `npm install`. No project from npm's registry was tried, since the tests go to no network.

## Why Ariadne does not guess

Until 2026-12-22 Ariadne inferred from names, sizes, dates and neighbouring files what a folder was. Five sets of folders were written by separate AI agents that had not seen the rules or the code, and each was scored once before anything was tuned on it. The first measure asked for the exact one of eight kinds, such as cache or project. After the fourth set it was changed to three answers, "keep", "can come back" and "unknown", because half of the wrong answers mixed up kinds that lead to the same decision. The aim was 95% right or honestly unknown, at most 15% unknown, and no folder to keep said to come back. Sets one to four are shown in both measures; for the three answers their old results were counted again. `tests/test_docs.py` counts this table from the answers in `bench/result-blind-*.json` and `bench/result-model.json` and the expected ones in the sets.

| Set | Eight kinds: right | Unknown | Wrong | Personal called something else | Three answers: right | Unknown | Wrong | To keep, but "can come back" |
|---|---|---|---|---|---|---|---|---|
| The one the rules were written on | 30 of 30 | 0 | 0 | 0 | 30 of 30 | 0 | 0 | 0 |
| `blind-1` | 23 of 30 | 3 | 4 | 1 | 25 of 30 | 3 | 2 | 0 |
| `blind-2` | 23 of 40 | 9 | 8 | 0 | 28 of 40 | 9 | 3 | 0 |
| `blind-3` | 31 of 40 | 5 | 4 | 0 | 32 of 40 | 5 | 3 | 0 |
| `blind-4` | 30 of 40 | 4 | 6 | 0 | 33 of 40 | 4 | 3 | 0 |
| `blind-5` | 41 of 60 | 7 | 12 | 2 | 48 of 60 | 7 | 5 | 2 |

The rules were rewritten between the sets. On the fifth set they still said "can come back" of a browser profile, because of one cache folder in it, and of a folder of software with somebody's own files among the installers. A rule that fits the folders it was made from says little about the next one, so the guessing was removed.

A model did not help either. On the 140 folders of the first four files, google/gemini-4-hydrogen got counts, sizes, file types and ages, and no names. It gave no usable answer for 20 folders, which count as unknown (`bench/result-model.json`):

| Eight kinds, 140 folders | Right | Unknown | Wrong | Personal called something else |
|---|---|---|---|---|
| Rules alone, tuned on these folders | 132 | 6 | 2 | 0 |
| Model alone | 102 | 31 | 7 | 4 |
| Rules, and the model for what they do not know | 132 | 3 | 5 | 2 |
