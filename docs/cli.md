# Command line

`gitfurl` with no arguments opens the window: the booklet window, or the classic one, which is deprecated and prints a line saying so, with `gitfurl --classic` (also `GITFURL_UI=tk`, or Window: Classic (deprecated) saved in Settings; `--qt` and `GITFURL_UI=qt` ask for the booklet window by name). When the booklet window cannot load or start, plain `gitfurl` prints one line on stderr and opens the classic window; see [Start the app](user-guide.md#start-the-app). The command line is opt-in, behind `gitfurl cli`. It uses the same code, the same plan and the same approval. This page lists every command and option, then recipes for common tasks. What happens inside a run is in [pipeline.md](pipeline.md); the longer explanations are in the [user guide](user-guide.md).

In a source checkout, write `PYTHONPATH=src python3 -m gitfurl` where this page says `gitfurl`. Downloads and the install script are in the [README](../README.md#get-it); the script's `--run` option previews a plan without installing gitfurl.

## The commands

```mermaid
flowchart LR
  g["gitfurl"] --> w["(no arguments)<br/>the booklet window"]
  g --> classic["--classic<br/>the classic window"]
  g --> h["-h, --help<br/>short usage"]
  g --> t["tui FILE<br/>terminal plan preview"]
  g --> c["cli"]
  c --> v["--version"]
  c --> doctor["doctor<br/>check the system (read-only)"]
  c --> install["install FILE<br/>preview or run an installer"]
  c --> queue["queue FILE...<br/>several installers, one approval"]
  c --> extract["extract FILE<br/>FreeArc files only, into an existing prefix"]
  c --> xinno["extract-inno FILE<br/>Inno Setup's own files, into an existing prefix"]
  c --> prefix["prefix"]
  prefix --> pc["create NAME"]
  prefix --> pl["list"]
  prefix --> pd["delete NAME"]
  prefix --> ps["start-command NAME<br/>print the chosen program's command (runs nothing)"]
  c --> log["log [PREFIX]<br/>the last run's timeline (read-only)"]
  c --> check["check PREFIX<br/>check the files gitfurl unpacked (read-only)"]
  c --> survey["survey FOLDER<br/>dry-run every installer in a folder (read-only)"]
  c --> rep["report [PREFIX]<br/>a scrubbed support report (read-only)"]
  c --> desk["desktop-entry<br/>add or remove gitfurl's menu entry"]
  c --> sets["settings games-folder [DIR]<br/>show, check or save the games folder"]
  c --> comp["completions fish|bash|zsh<br/>print a shell completion script"]
```

Anything else after `gitfurl` (for example `gitfurl install`) is refused with status 2 and a hint to use `gitfurl cli`.

Common rules:
- **Approval.** Commands with an approval step print a plan and ask you to type `yes`. `--yes` approves without asking. If approval is needed and there is no terminal or `--yes`, the command refuses. A path supplied to `report` requests a file write directly.
- **Dry run.** `--dry-run` previews the action. For `install`, `extract` and `extract-inno`, an `.iso` input still needs approval to attach it read-only before the plan can be shown.
- **Root.** Installer and extraction runs and prefix changes have root guards. Writing a requested `report` file has no root check.
- **Exit status.** 0 success; 1 an error (nothing was done, or the run failed); 2 not approved, or a memory check stopped it; 130 stopped with Ctrl-C.

## Options

The **Route** column says where an option has an effect: **both**, **native** (gitfurl unpacks the archives itself; Setup is not run) or **Setup** (Setup runs under Wine or Proton). See [How gitfurl picks the route](user-guide.md#how-gitfurl-picks-the-route).

### `gitfurl cli install INSTALLER`

| Option | What it does | Default | Route |
|---|---|---|---|
| `INSTALLER` | A local installer or a disc image (`.iso`), attached read-only after approval. | required | both |
| `--prefix NAME` | The dedicated prefix to use: 1 to 64 letters, digits, `-` or `_`. | `default` for a dry run; a real run needs it | both |
| `--dry-run` | Show the plan without installing; an image still needs the attachment step. | off | both |
| `--json` | With `--dry-run`: print the plan as one JSON object instead of text (see [JSON output](#json-output)). Refused without `--dry-run`. | off | both |
| `--create-prefix` | Create the prefix first if it does not exist. | off | both |
| `--route auto\|native\|wine` | Who picks the route. `auto`: gitfurl, and it says why. `native`: unpack the archives, or refuse with the reason. `wine`: always run Setup. | `auto` | both |
| `--link-names` | When the setup expects archives under other names, use one clear mapping (`other-01.bin` for `fg-01.bin`). Setup route: Setup runs from a folder of links that gitfurl removes afterwards. Native route: the archives are read under their own names. The route check counts them as named either way. | off | both |
| `--accept-bad-index-crc` | Read a FreeArc index or footer whose CRC-32 is wrong, with a warning. Each file's CRC is still checked. | off | native |
| `--keep-bad-file-crc` | Keep a file whose CRC-32 does not match instead of removing it, and list it. Its size must still match. Only for an installer you trust. | off | native |
| `--verify-md5-list` | Inno Setup installers: check each written file that the setup's own MD5 list (a `.md5` file among its own files, read in memory) names against that list instead of the archive's CRC-32; a mismatch is handled like a bad CRC-32. Refused when the setup ships no list, or when its list names none of the files this run writes. | off | native |
| `--dest WINPATH` | The install folder: a new folder on the prefix's drive C:, for example `'C:\Games\My Game'`. Not in `C:\windows`, `C:\users` or `C:\ProgramData`. Native route: gitfurl unpacks into it, creates missing folders above it and follows no link. Setup route (Inno Setup only; refused for other installers): passed with `/DIR=`, so with `--unattended` Setup installs there, and in Setup's wizard it is the suggested folder you can still change. | `C:\Games\PREFIX`; Setup's own default in its wizard | both |
| `--apply-setup-entries` | After a complete unpack, also add the registry values and menu entries the setup declares that gitfurl can apply exactly, without Wine. | off | native |
| `--runtime wine\|proton` | Run Setup with Wine, or with Proton through `umu-run`. `proton` makes the automatic route Setup. | `wine` | Setup |
| `--proton-path DIR` | The Proton folder you already have. Never downloaded. | `$PROTONPATH` | Setup |
| `--wine-addons` | When gitfurl creates the prefix with the wine runtime, let Wine show its Mono and Gecko dialogs. | off | Setup |
| `--portable`, `--offline` | Run Setup in bwrap with an isolated network namespace and reduced host writes. Wine only; not with `--link-names`. Prefix creation runs outside bwrap. Makes the automatic route Setup; does not apply to explicit native extraction. | off | Setup |
| `--unattended` | Inno Setup only: run without the wizard (`/VERYSILENT` and friends), into `C:\Games\PREFIX` (or the `--dest` folder), and read Inno's log afterwards. Makes the automatic route Setup. | off | Setup |
| `--language NAME` | Inno Setup: the language to pick (its `[Languages]` name). On a terminal gitfurl otherwise asks; with `--yes` or no terminal it takes the script's default. On the native route (not asked there; default: the script's first language) it leaves out archives the setup's own entries mark for other languages. See [Setup's choices](user-guide.md#setups-choices-inno-setup). | asked | Setup with `--unattended`; native |
| `--type NAME` | Inno Setup: the setup type, for example `full` or `custom`. | asked | Setup with `--unattended`, native with `--apply-setup-entries` |
| `--components A,!B` | Inno Setup: components to select (`A`) or deselect (`!B`); the others keep the script's default. | asked | Setup with `--unattended`, native with `--apply-setup-entries` |
| `--tasks X,!Y` | Inno Setup: tasks to check (`X`) or uncheck (`!Y`); the others keep the script's default. | asked | Setup with `--unattended`, native with `--apply-setup-entries` |
| `--wine-debug CHANNELS` | Set `WINEDEBUG` for the run, for example `err+all`. Makes the automatic route Setup. | not set | Setup |
| `--show-changes` | After the run, list what Setup changed (files, registry keys). Makes the automatic route Setup. | off | Setup |
| `--setup-sound` | Let Setup play its sound. By default Wine's audio drivers are off for the Setup run only (`winealsa.drv,winepulse.drv,wineoss.drv,winecoreaudio.drv=d` merged into `WINEDLLOVERRIDES`); never for wineboot or the installed program. Does not change the route. | muted | Setup |
| `--find-exe` | After the run, guess which new program was installed. | off | Setup |
| `--setup-answer BUTTON` | With `--unattended`: the answer to a message box Setup shows itself (OK, Cancel, Yes, No, Retry, Ignore, Abort). Repeatable; used in order, each written in the timeline. Without it gitfurl asks on a terminal, otherwise only reports the box. Sending needs `xdotool`. | none | Setup with `--unattended` |
| `--stall-after SECONDS` | Print an advisory note each time nothing moves for this long. Never stops anything. | off | Setup |
| `--no-memory-limit` | Setup route: run without the systemd memory scope. Native route: create the prefix without it, and skip the check of the decoders' memory against free memory. | the limit is on | both |
| `--progress` | Print what the run is doing at each interval. Setup route: the payload read, the rate, an estimate and gitfurl's own processes with their CPU and memory. Native route: the data block (and which archive of how many, when there is more than one, added at the end of the line), each decoder's counters, the files done, the rates and an estimate. Several lines on a terminal, one line otherwise. See [What gitfurl shows while it works](user-guide.md#what-gitfurl-shows-while-it-works). | off | both |
| `--progress-interval SECONDS` | Seconds between two `--progress` outputs. Must be above 0. | `10` | both |
| `--timeline` | Also print the timeline rows as they come. The timeline is saved either way. | off | both |
| `--detailed-log` | Also write a JSON-lines event log beside the log. | off | both |
| `--scan` | Scan the installer and the files beside it that run code with the `clamscan` on PATH first. A match or a scan error stops the run. Stays opt-in on the command line, also when the windows start with the scan on. | off | both |
| `--allow-scan-hit` | With `--scan`: run even if ClamAV matched a signature. Never overrides a scan error. Refused without `--scan`. | off | both |
| `--scan-timeout SECONDS` | With `--scan`: stop the scan after this long. | `600` | both |
| `--cleanup none\|installer\|folder` | After a complete run, delete the installer, or every file in its folder. Skipped after an error, a Stop, or a kept CRC mismatch. | `none` | both |
| `--delete-image` | Only for a disc image (`.iso`) gitfurl attaches: after a successful install (exit status 0 without a Stop; native: every CRC-32 matching), detach the disc, check that the image is the file that was read, ask a last question and delete only that file. `--yes` alone never deletes it; with `--yes` and `--delete-image` the question is answered yes. A refused or failed delete is a message ("Kept NAME.iso: reason") and does not change the exit status. See [Deleting the disc image](user-guide.md#deleting-the-disc-image). | off | both |
| `--yes` | Approve without typing `yes`. | off | both |

When an option does not apply to the route taken, the plan says so: `--apply-setup-entries` and `--keep-bad-file-crc` on the Setup route; `--wine-addons`, `--stall-after`, `--setup-sound` and, with `--route native`, the Setup-only options on the native route. Two say nothing: `--find-exe` on the native route (which lists program candidates by itself), and `--accept-bad-index-crc` on the Setup route.

On main (not yet released), after a Setup run that exited with a non-zero status or was stopped, `install` prints "What probably went wrong": at most three hints read from the run's logs, each with its next step and the log line it matched (paths relative to the prefix). They are advice only and change neither the run nor its exit status. `--json` has no hints, because it works only with `--dry-run`. See [When Setup fails](user-guide.md#when-setup-fails).

### `gitfurl cli queue INSTALLER...`

Several installers, approved once and run one after another. The preview shows the route, size, prefix and full plan for each entry, including any scan override. Planning reads files without starting any programs. Before each entry starts, gitfurl compares a fresh plan and the input file contents with the approval, and checks the prefix, free space and memory. It skips entries whose plans or inputs changed and reports why. Entries that pass use their approved plans. The summary shows the result and log for each entry, and each timeline records “Approved with the queue”.

A plan that needs an unavailable runtime is refused, including in a dry run. A new or changed free-space shortfall skips an entry at startup. The Setup route can proceed with the space warning shown at approval.

| Option | What it does | Default |
|---|---|---|
| `--prefix NAME` | The prefix of each installer, in order: give it once per installer, or not at all. Without it each prefix is named after its setup, as the window names it (`name-2` when a folder of that name exists). Two entries with the same prefix are refused before anything runs. | named after the setup |
| `--dry-run` | Print every entry's plan and the approval text without changing files. | off |
| `--keep-going` | After a failed entry, go on with the next one. Without it the queue stops at the first failure and the rest are "Not started". | off |
| `--json` | With `--dry-run`: one JSON object, `gitfurl.queue/1` (below). Refused without `--dry-run`. | off |
| `--create-prefix`, `--wine-addons`, `--no-memory-limit`, `--progress`, `--timeline`, `--detailed-log`, `--scan`, `--allow-scan-hit`, `--runtime`, `--proton-path`, `--route` | As for `install`, for every entry. | as for `install` |
| `--yes` | Approve the queue without typing `yes`. | off |

Use `install` for disc images, cleanup, disc-image deletion, a custom destination, unattended Setup or Setup's choices. The queue waits for interactive Setup to finish. Ctrl-C stops the current entry and prevents the next from starting. For Wine runs without offline isolation, Ctrl-C leaves a Wine server gitfurl found running before Setup started. If the lock was free or gitfurl could not check it, it asks the prefix's server to exit with `wineserver -k`.

Exit status **0** means every entry finished successfully. **1** means that at least one entry failed, was skipped or did not start. **2** means that the queue was refused before anything ran. **130** means it was interrupted.

### `gitfurl cli extract INSTALLER`

Files only: the FreeArc archives beside the installer go into `C:\Games\PREFIX` of an existing prefix. Setup is not run. Methods: storing, lzma, exe, x86, delta, rep, 4x4 (with lzma or tor), srep, cm, rolz, tor, grzip, bz3, mpz and precomp, alone or chained. cm and rolz must be last in a chain; mpz and precomp must be first. cm, tor (including inside 4x4), grzip, bz3, mpz and precomp need the native module. See [Native extraction (FreeArc)](user-guide.md#native-extraction-freearc).

| Option | What it does | Default | Route |
|---|---|---|---|
| `INSTALLER` | The installer or a disc image (`.iso`), attached read-only after approval. The FreeArc archives beside the installer are read. | required | native |
| `--prefix NAME` | An existing dedicated prefix. | required | native |
| `--dry-run` | Show the plan without extracting; an image still needs the attachment step. | off | native |
| `--json` | With `--dry-run`: print the plan as one JSON object instead of text (see [JSON output](#json-output)). Refused without `--dry-run`. | off | native |
| `--yes` | Approve without typing `yes`. | off | native |
| `--accept-bad-index-crc` | As for `install`. | off | native |
| `--keep-bad-file-crc` | As for `install`. | off | native |
| `--verify-md5-list` | As for `install`. | off | native |
| `--dest WINPATH` | As for `install`. | `C:\Games\PREFIX` | native |

With either CRC option or `--verify-md5-list` on, `extract` also writes a log and a timeline.

### `gitfurl cli extract-inno INSTALLER`

The files Inno Setup itself holds for the program folder (`{app}`) go into `C:\Games\PREFIX` of an existing prefix. Setup is not run. See [Native extraction (Inno Setup's own files)](user-guide.md#native-extraction-inno-setups-own-files).

| Option | What it does | Default | Route |
|---|---|---|---|
| `INSTALLER` | The Inno Setup installer (setup.exe) or a disc image (`.iso`), attached read-only after approval. | required | native |
| `--prefix NAME` | An existing dedicated prefix. | required | native |
| `--dry-run` | Show the plan without extracting; an image still needs the attachment step. | off | native |
| `--json` | With `--dry-run`: print the plan as one JSON object instead of text (see [JSON output](#json-output)). Refused without `--dry-run`. | off | native |
| `--yes` | Approve without typing `yes`, and fill in unanswered choices with the script's defaults. Explicit answers are kept. | off | native |
| `--language NAME`, `--type NAME`, `--components A,!B`, `--tasks X,!Y` | As for `install`: they decide which of Inno Setup's own files that name components, tasks or languages are extracted. | asked | native |

### `gitfurl cli prefix create NAME`

| Option | What it does | Default |
|---|---|---|
| `NAME` | The new prefix's name. | required |
| `--runtime wine\|proton` | Create it with `wine wineboot --init`, or `umu-run wineboot --init`. Use the runtime its installs will use. | `wine` |
| `--proton-path DIR` | The Proton folder you already have. | `$PROTONPATH` |
| `--wine-addons` | Let Wine show its Mono and Gecko dialogs. Refused with `--runtime proton`. | off |
| `--yes` | Approve without typing `yes`. | off |

### `gitfurl cli prefix list`

`--json` prints the same as one JSON object (see [JSON output](#json-output)). Prints the games folder in use, its file system and free space, and the prefixes in it. When another games folder is in use and the default folder still holds prefixes, it says how many (they are not moved).

### `gitfurl cli prefix delete NAME`

Deletes a prefix in gitfurl's prefixes folder and the menu entries gitfurl wrote for it. See [Deleting a prefix](user-guide.md#deleting-a-prefix).

| Option | What it does | Default |
|---|---|---|
| `NAME` | The prefix to delete. | required |
| `--dry-run` | Show the plan and delete nothing. | off |
| `--yes` | Approve without typing `yes`. | off |

### `gitfurl cli prefix start-command NAME`

Prints the command line that would start the program you chose for the prefix (in the window's Library, **Program…**) with the runtime gitfurl recorded for it, quoted for a POSIX shell, for example:

```
WINEPREFIX=/home/you/.local/share/gitfurl/prefixes/game WINEDLLOVERRIDES=winemenubuilder.exe=d /usr/bin/wine 'C:\Games\Game\Game.exe'
```

Nothing is run. Exit status: 0 printed; 2 no program chosen for the prefix yet; 1 a name gitfurl would not use, a Proton prefix ("not available for Proton prefixes yet"), a runtime gitfurl does not know, or one it cannot use ("runtime record not usable", or a `wine` path that is not there or not executable; checked with `os.access`, nothing is run). When the prefix has no runtime record (made before this version), gitfurl looks in its own logs of runs in that prefix: `umu-run` there means a Proton prefix (exit 1); a `wine` path there is used, with a note on stderr naming the log; with nothing there it prints "runtime not recorded" and exits 1 (it never guesses `wine`). See [Choosing the program](user-guide.md#choosing-the-program-and-its-start-command).

### `gitfurl cli doctor`

Read-only. `--json` prints the report as one JSON object (see [JSON output](#json-output)). It reports:
- the platform, memory and CPU threads;
- the versions of `wine`, `bwrap`, `umu-run`, `innoextract` and `clamscan` (with the ClamAV database date), plus `xdotool` for sending an approved answer to a Setup message box;
- `PySide6: <version> (importable) (the booklet window)`, from the same import check the window makes before it starts; when it fails, v1.7.0 reports the reason and suggests `pip install PySide6-Essentials`. On main (not yet released), a missing host library gets a system-package hint, a missing bundled PySide6 gets a release-build message, and a missing source dependency gets the hint `pip install PySide6-Essentials`;
- `tkinter: available (importable) (the classic window)`, or why not;
- which stages the native module decodes (`native decoders: cm, rolz, tor, grzip, mpz, bz3`, or "not installed");
- whether the memory limit can be used;
- the games folder in use, with its file system and free space;
- in portable mode, `portable: <folder> (<file system>)`, with a note when the drive cannot hold prefixes or keep logs private.

On Debian and Ubuntu with `apt-get` on PATH, a missing `wine`, `bwrap`, `clamscan`, `xdotool` or tkinter gets a preview command such as `apt-get --simulate install wine`. A simulation changes no packages. Gitfurl only prints these commands and never runs them.

### `gitfurl cli log [PREFIX]`

| Option | What it does | Default |
|---|---|---|
| `PREFIX` | Print this prefix's latest timeline. | needed unless `--all` |
| `--all` | List the timelines kept, for this prefix or for every prefix. | off |

### `gitfurl cli check PREFIX`

Checks the files the native route wrote into a prefix against the record gitfurl kept while it unpacked them: each file is read again and its size and CRC-32 compared. Read-only: nothing is run, created, changed or deleted, and only files gitfurl itself wrote are read; files added since are not looked at. It prints "N of M files match; K changed; J missing." and then the changed and missing paths, relative to the folder they were unpacked into. Ctrl-C stops it between files (status 130). See [Checking installed files](user-guide.md#checking-installed-files).

| Option | What it does | Default |
|---|---|---|
| `PREFIX` | The prefix to check. | needed |
| `--json` | Print the result as one JSON object (`gitfurl.check/1`). | off |

Exit status: 0 every file the record lists matches, the record is whole and its unpack finished; 1 a file changed or is missing, a line of the record could not be read (it is reported, and its file is not counted as matching), the record has lost lines (its end line counts another number of files), or the unpack it records did not finish; 2 nothing to check (gitfurl has no record of these files: they were installed by Setup on the Wine/Proton route, or unpacked before this version; the record lists no files ("The record lists no files."); the record cannot be read; it names a folder outside the prefix, or a folder on the way is now a link; or there is no such prefix); 130 stopped.

The record is `<prefix>-<stamp>.files.jsonl` in gitfurl's log folder (`logs/` in the portable folder in portable mode), mode 0600; gitfurl trusts nothing in it beyond what it checks: the folder it names must be the prefix folder or below it (as written, and with links resolved) and is then opened from the prefix without following a link, a file line must be a plain relative path below that folder with at most 64 parts, and a line longer than 64 KiB is skipped and reported. A destination that cannot be a file name on this system (for example one with a lone surrogate) is refused like one outside the prefix. Which records count: a record made in another prefix folder of the same name is left aside; for each folder, only the newest record; an older record whose folder is gone, when a newer unpack went to another folder, is left aside (with a note); every other record is checked.

### `gitfurl cli survey FOLDER`

On main (not yet released). A dry run of installers in a folder: for each one, the route gitfurl would pick (native, or Setup under Wine/Proton) and why, in one short line, with the bytes to write, the memory estimate, the number of FreeArc archives, the methods that keep it from the native route (by the names gitfurl prints, with their status, for example `lolz (needs Setup)`) and, for Inno Setup, whether the setup ships its own MD5 list. Then the totals: how many installers, how many native, Setup, not recognised and could not be read, and the most common blocking methods with their counts. See [Survey a folder](user-guide.md#survey-a-folder).

It uses only the dry run's own planning (headers and the archives' own indexes, bounded reads): nothing is installed, unpacked, created or run, and without `--images` nothing but file reads happens. The installers are the `.exe` files in `FOLDER` and one level down. `FOLDER` may itself be a symbolic link and is followed. Links inside it are skipped. The listing checks up to 20,000 folder entries and lists up to 2,000 installers and disc images combined. The report notes when a limit cuts the listing short. Each file that is not an Inno Setup or FreeArc installer is a "not recognised" row. Each installer has a time limit of 60 seconds; one that takes longer or cannot be read becomes a row ("could not read: ...") and the survey goes on. Text from the archives (titles, the names inside) is never shown; the installers' own file and folder names are, with undecodable filename bytes escaped.

| Option | What it does | Default |
|---|---|---|
| `FOLDER` | The folder of installers. | needed |
| `--depth N` | Also look in folders down to N levels below `FOLDER` (0 to 3). | 1 |
| `--images` | Also attach each disc image (`.iso`) read-only, one at a time, plan the Setup on it, and detach it right after, also after an error, a time-out or Ctrl-C. A disc is never detached while its planning may still read from it: after a time-out, Stop or Ctrl-C the planning gets 10 seconds to end; if it has not, the image stays attached, stderr says so, and gitfurl waits for that planning to end (it never kills it) and then detaches the image before attaching another or exiting. A detach failure stops further attachments. This runs `udisksctl`, so the plan is printed and you type `yes` first; refused as root. Without it, disc images are listed as skipped. | off |
| `--yes` | With `--images`: approve attaching without typing `yes`. | off |
| `--json` | Print the survey as one JSON object (`gitfurl.survey/1`). With `--images` it needs `--yes`, and the plan goes to stderr. | off |

The text output is a table, a line per installer with its reason under it, then the totals:

```
RESULT          KIND       ARCHIVES   TO WRITE     MEMORY  INSTALLER
native          Inno              1  500 bytes    2.0 MiB  alpha game/setup.exe
    gitfurl can unpack every archive itself; Setup is not needed
Setup           Inno              1  510 bytes          -  beta/setup.exe
    uses a method gitfurl does not decode; blocking: lolz (needs Setup), a method gitfurl does not recognise
not recognised  unknown           -          -          -  tool.exe
    not an Inno Setup or FreeArc installer gitfurl recognises
skipped         disc image        -          -          -  disc.iso
    disc image, not attached (use --images)

3 installers: 1 native, 1 Setup, 1 not recognised, 0 could not be read.
```

Exit status: 0 when the survey completes, also with rows that could not be read; 1 when the folder cannot be read (or a disc image could not be detached; the device is named with the commands that remove it); 2 not approved (`--images`); 130 stopped with Ctrl-C (a disc image attached then is detached first).

### `gitfurl cli report [PREFIX]`

A support report of a run: its log, timeline and detailed log with the software's name, file names, checksums, your user and host names and paths replaced by placeholders, and sizes rounded. It is printed, or written to a new file. Nothing is sent anywhere; read it before you share it. See [Getting help: a support report](user-guide.md#getting-help-a-support-report).

| Option | What it does | Default |
|---|---|---|
| `PREFIX` | Report this prefix's latest run. | needed unless `--log` |
| `--run STAMP` | The run with this stamp (`YYYYMMDD-HHMMSS`, as in the log's name). | latest |
| `--all-runs` | Every run of the prefix that is kept. | off |
| `--log FILE` | A log or timeline file given directly, with the other files of its run, or Inno Setup's own log (`/LOG`). A plain name such as `run1.log` is a file in the current folder, never a prefix. A file that is neither gitfurl's (`PREFIX-YYYYMMDD-HHMMSS.log` and the other run files) nor an Inno log is read as a gitfurl log, and the report says so. | not set |
| `--exact-sizes` | Keep exact sizes and byte counts. Exact sizes can identify the software. | rounded |
| `-o FILE`, `--output FILE` | Write to a new file (mode 0600). An existing file, or a link there, is refused. | print |
| `--show-removed` | Also list what was replaced, by category and count, never the values. | off |

### `gitfurl cli desktop-entry`

Adds a menu entry and an icon for the window in your own data folder. See the [README](../README.md#getting-started).

| Option | What it does | Default |
|---|---|---|
| `--remove` | Remove the entry and icon gitfurl wrote; files it did not write are left. | off |
| `--dry-run` | Show the plan and change nothing. | off |
| `--yes` | Approve without typing `yes`. | off |

### `gitfurl cli settings games-folder [DIR]`

Shows the games folder (where new prefixes are made). With `DIR` it checks that folder, prints what it found (file system, free space, problems) and, after you type `yes`, saves it; a new folder is made with mode 0700. Prefixes already made are not moved. See [The games folder](user-guide.md#the-games-folder).

| Option | What it does | Default |
|---|---|---|
| `DIR` | The folder to save. | show only |
| `--default` | Go back to the default folder (`$XDG_DATA_HOME/gitfurl/prefixes`). | off |
| `--dry-run` | Check only; save nothing. | off |
| `--yes` | Approve without typing `yes`. | off |

### `gitfurl cli completions fish|bash|zsh`

Prints a completion script for that shell to stdout. It writes no file; see [Shell completions](#shell-completions) for where to put it.

### `gitfurl cli`

| Option | What it does |
|---|---|
| `--version` | Print gitfurl's version. |
| `--games-folder DIR` | Before the command: use DIR as the games folder for this command only (not saved). It must exist and pass the same checks; for example `gitfurl cli --games-folder ~/.local/share/gitfurl/prefixes prefix list` lists the default folder while another is saved. |
| `-h`, `--help` | Help; also after any command, for example `gitfurl cli install --help`. |

**Environment variable `GITFURL_PORTABLE`.** `GITFURL_PORTABLE=/full/path/to/gitfurl-data` turns on portable mode: settings (`config/`), logs (`logs/`), the staging folder (`staging/`) and the default games folder (`prefixes/`) live in that folder instead of your home folder. The folder must exist (gitfurl never makes it), be yours, not be a link and not be writable by other users (its subfolders too); otherwise gitfurl stops with the reason. A folder named `gitfurl-data` beside the program does the same without the variable. In portable mode `desktop-entry` is refused (`--remove` still works). See [Portable mode](user-guide.md#portable-mode).

## JSON output

`--json` prints one JSON object on stdout instead of the text, for scripts: on `doctor`, `prefix list`, `check`, and the dry runs of `install`, `queue`, `extract` and `extract-inno`. The object is built from the same data as the text, so both say the same things.

- Every object has a `"schema"` field, `gitfurl.<thing>/1`. A later change that removes or renames a key gets a new number; new keys may be added within the same number.
- Paths are strings. A key that does not apply is `null` (or an empty list or object); the keys are always there.
- What the text shows as a warning or a note is in `notes` (or `stops`), never printed beside the JSON. Errors go to stderr, and then no JSON is printed. The exit status is the same as without `--json`.
- `--json` changes nothing about what runs: a dry run stays a dry run and starts no program. On `install`, `extract` and `extract-inno` it is refused without `--dry-run` (status 1, nothing read or run), because a real run asks for your approval on the terminal and prints its progress as text. It is also refused for a disc image (`.iso`), since attaching one needs your approval.
- It shows nothing the text does not show; it is not scrubbed like the support report (`report`), so check it before you share it.

**`gitfurl.plan/1`** (`install --dry-run --json`, `extract --dry-run --json`, `extract-inno --dry-run --json`)

| Key | Meaning |
|---|---|
| `schema` | `"gitfurl.plan/1"` |
| `command` | `install`, `extract` or `extract-inno` |
| `dry_run` | always `true` |
| `route` | `install`: `wine` or `native` (the route gitfurl picked or you asked for). `extract`: `native`. `extract-inno`: `inno-files` |
| `installer` | the installer's path |
| `prefix` | the prefix name (`default` when a dry run names none) |
| `prefix_path` | the prefix folder |
| `preview` | Wine/Proton route: the command as the text's `command:` line shows it; else `null` |
| `argv` | Wine/Proton route: that command as a list of arguments; else `null` |
| `working_dir` | Wine/Proton route: Setup's working folder; else `null` |
| `env` | Wine/Proton route: the environment variables set for Setup (`WINEPREFIX`, ...), as an object; else `null` |
| `sections` | the plan's text, by part: an object of lists of lines, as the text prints them without their indent and in the same order. The parts that can appear: `setup_choices`, `games_folder`, `if_created`, `desktop`, `sound`, `prerequisites`, `portable`, `link_names`, `setup_folder`, `setup_prompts`, `scan`, `memory_limit`, `plan` (the native and extract plans), `detection` (it holds the `route:` line with the reasons), `preflight`. A part with nothing to say is left out |
| `stops` | why a real run would stop now (the text's "a real run would stop now: ..." lines, without that start); empty when nothing stops it |
| `notes` | the other lines: "DRY RUN: ...", options that do not apply to the route, the reminders at the end |
| `methods` | `install`: the distinct named and unrecognised methods found across all stages of data blocks in the readable archive indexes checked by the automatic native check, including when a Setup-only option chose Setup. Each entry has a `name` (gitfurl's spelling) and `status`: `planned` (support is being worked on) or `needs-setup` (Setup would be used). All unrecognised methods share one entry with `name` and `status` both `null`. The array is empty when the check is skipped (for example with `--route wine`), no archive index can be read, or no named or unrecognised unsupported method is found. Other refusals, such as unsupported settings or a missing native module, may have an empty array. The array is always empty for `extract` and `extract-inno`. A refused `--route native` reports its error on stderr and emits no plan. |

**`gitfurl.queue/1`** (`queue --dry-run --json`)

| Key | Meaning |
|---|---|
| `schema` | `"gitfurl.queue/1"` |
| `dry_run` | always `true` |
| `keep_going` | whether `--keep-going` was given |
| `entries` | one object per installer, in order: `index` (from 1), `installer` (its path), `prefix` (the name), `route` (`native` or `wine`; `null` when no plan could be made), `summary` (the approval's line), `plan` (that entry's `gitfurl.plan/1` object, or `null`) |
| `refused` | why the queue would be refused, one line per reason (an entry whose plan cannot be made, or a stop of an entry's plan); empty when it can run. With reasons the exit status is 2 |
| `notes` | "DRY RUN: ..." and the check made again before each entry |

A bad argument, a prefix used twice or a disc image is an error on stderr, with no JSON and status 2.

**`gitfurl.doctor/1`** (`doctor --json`)

| Key | Meaning |
|---|---|
| `schema` | `"gitfurl.doctor/1"` |
| `platform`, `machine` | as the text's `platform:` and `machine:` lines |
| `tools` | each probed program (`wine`, `bwrap`, `umu-run`, `innoextract`, `clamscan`, `xdotool`, `PySide6`, `tkinter`): an object with `path`, `version` and `problem` (`null` when it worked) |
| `clamscan` | when the clamscan probe succeeds: `engine` and `database` (the database lines); `null` if missing or the probe fails |
| `native_decoders` | as the `native decoders:` line |
| `memory_limit` | as the `memory limit:` line |
| `games_folder` | as the `games folder:` line |
| `portable` | the portable mode lines (empty when it is off) |
| `package_previews` | on Debian and Ubuntu, the preview commands: a list of `purpose` and `command` |
| `notes` | `["Nothing was installed or changed."]` |

**`gitfurl.prefixes/1`** (`prefix list --json`)

| Key | Meaning |
|---|---|
| `schema` | `"gitfurl.prefixes/1"` |
| `prefix_root` | the games folder in use |
| `games_folder` | as the `games folder:` line (with how it was chosen, its file system and free space) |
| `prefixes` | the prefix names, sorted |
| `notes` | the note about prefixes left in the old folder, if any |

**`gitfurl.check/1`** (`check PREFIX --json`)

| Key | Meaning |
|---|---|
| `schema` | `"gitfurl.check/1"` |
| `prefix`, `prefix_path` | the prefix name and folder |
| `has_record` | `false` when gitfurl has no record of the prefix's files (then the exit status is 2) |
| `records` | the records used: `file` (the record), `destination` (the folder on disk), `target` (as Windows sees it), `stamp` (the unpack's `YYYYMMDD-HHMMSS`) and `complete` (`false` when that unpack was stopped or failed; the record then lists only the files written before) |
| `files`, `checked`, `matched` | files in the records, files checked (fewer when stopped) and files that match |
| `changed_count`, `missing_count` | how many changed and how many are missing |
| `unreadable` | lines of the record that could not be used (their files were not checked) |
| `duplicates` | file lines that repeat a path (each path is counted once) |
| `changed` | the changed files: `path` (relative to the destination) and `why` (`content differs`, `size N, was M`, `not a file`, `now a link`, `could not be read: ...`); at most 10,000 listed, the counts are exact |
| `missing` | the missing paths; at most 10,000 listed |
| `stopped` | `true` when Ctrl-C stopped the check |
| `summary` | the text's first line |
| `notes` | a record whose end line does not agree with its lines, records that were left aside (of an earlier prefix of the same name, unreadable, or of a folder that is gone), and that only gitfurl's own files are checked |

With no such prefix, or an invalid name, the error goes to stderr and no JSON is printed (status 2).

**`gitfurl.survey/1`** (`survey FOLDER --json`)

| Key | Meaning |
|---|---|
| `schema` | `"gitfurl.survey/1"` |
| `folder` | the folder surveyed (absolute) |
| `depth` | the folder levels looked in below it |
| `images` | `true` when gitfurl successfully attached at least one disc image for planning |
| `complete` | whether listing finished and all listed candidates selected for planning were processed, including any error rows |
| `stopped` | whether the user stopped the survey |
| `rows` | one per installer, then one per disc image, sorted by path within each: see below |
| `totals` | `installers` (the rows other than skipped disc images), `native`, `setup`, `not_recognised`, `could_not_read`, `images_skipped`, and `blocking`: a list of `name`, `status` and `count` (installers that use it), the most common first |
| `notes` | folders that could not be read, a listing that stopped early, a disc image that was not detached cleanly |

Each row:

| Key | Meaning |
|---|---|
| `path` | the installer's path relative to `folder`, with `/` |
| `result` | `native`, `setup`, `not-recognised`, `skipped` (a disc image without `--images`) or `error` (could not read) |
| `kind` | `inno`, `freearc`, `unknown` or `disc-image` |
| `route` | `native` or `setup`; `null` for the other results |
| `why` | a short reason, which can include cleaned helper messages for disc image errors |
| `write_bytes` | bytes the files take: the native plan's total, or for Setup the archives' own indexes when they belong to the installer; `null` when not known |
| `write_bytes_partial` | `true` when `write_bytes` sums only the readable indexes (shown as “at least” in text) |
| `memory_bytes` | the native plan's memory estimate (the most one data block's decoders hold at once); `null` otherwise |
| `archives` | FreeArc archives found for the installer; `null` when not looked for |
| `blocking` | the methods that keep it from the native route: `name` (gitfurl's own spelling, or "a method gitfurl does not recognise" / "a method gitfurl does not handle") and `status` (`needs-setup`, `planned`, or `""` for a method gitfurl cannot name) |
| `md5_list` | Inno Setup: whether the setup ships its own MD5 list; `null` for other kinds |
| `on_disc` | `true` when the row was planned on the Setup of an attached disc image |

For example, `gitfurl cli install setup.exe --dry-run --json | jq -r .route` prints the route.

## Shell completions

`gitfurl cli completions SHELL` prints a script that completes gitfurl's commands, options and their choices (`--runtime wine|proton`, `--route`, `--cleanup` and so on), prefix names, and files and folders where an option takes one. Save it once where your shell looks for completions:

    gitfurl cli completions fish > ~/.config/fish/completions/gitfurl.fish
    gitfurl cli completions bash > ~/.local/share/bash-completion/completions/gitfurl
    mkdir -p ~/.zfunc && gitfurl cli completions zsh > ~/.zfunc/_gitfurl

For zsh, put `fpath=(~/.zfunc $fpath)` before `compinit` in `~/.zshrc`. Bash needs the bash-completion package for that folder; without it, add `source <(gitfurl cli completions bash)` to `~/.bashrc`. Open a new shell afterwards.

- The script is made from the command line's own definition, so it lists exactly the commands and options of the gitfurl that printed it. After an update, print it again.
- Prefix names (`--prefix`, `prefix delete`, `log`, `report`) are read when you press Tab: the script runs `gitfurl cli _complete prefixes`, which lists the folder names in the games folder in use, including portable mode and a games folder saved in Settings (not one given with `--games-folder` on the line being completed). It reads folder names only, gives only names a prefix can have (the rule for `prefix create`; a folder named otherwise, for example with a space, a quote or `$(...)`, is left out), and prints nothing when there is no prefix folder. `_complete` is for the scripts and is not shown in `--help`.
- fish shows a short description beside each command and option, and completes `--option=value` as well. bash and zsh complete the same words; bash shows no descriptions.

Tested on 2026-12-01: each script parses (`fish --no-execute` with fish 4.9.3, `bash -n`, `zsh -n` with zsh 5.9.2); fish's and bash's completions were run against a stand-in `gitfurl` in the tests; zsh's only with its completion functions replaced by stand-ins, not in an interactive zsh.

## Recipes

Each recipe is a task, then the command. Use `--dry-run` to preview commands that offer it.

**See what would happen, change nothing.**

    gitfurl cli install setup.exe --dry-run

The plan names the route and why, the prefix, every step, and the checks. Nothing runs.

**Install into a new prefix.**

    gitfurl cli install setup.exe --prefix mygame --create-prefix

gitfurl picks the route. Without `--create-prefix` the prefix must exist already (`gitfurl cli prefix create mygame`).

**The setup looks for archives under other names.**

    gitfurl cli install setup.exe --prefix mygame --link-names

The plan shows which archive stands for which name, or why there is no clear mapping. Your files are not renamed. Whether Setup under Wine finds its archives through the links has not been tested.

**The archive's checksums are wrong, but I trust it.**

    gitfurl cli install setup.exe --prefix mygame --accept-bad-index-crc

This reads an index or footer whose CRC-32 is wrong, with a warning. Each file is still checked, and a file that fails is removed. If files then fail their CRC-32 and you still trust the installer, run again into a new prefix (or delete the destination folder first) with:

    gitfurl cli install setup.exe --prefix mygame2 --create-prefix --accept-bad-index-crc --keep-bad-file-crc

Warning: gitfurl cannot tell a damaged file from an archive with wrong checksums. With `--keep-bad-file-crc` every kept file is listed with its stored and computed CRC-32, and `--cleanup` is skipped so the installer stays. Both options are off by default and last for one run.

**Every file fails its CRC-32, but the setup ships its own MD5 list.** Some installers' archive indexes hold CRC-32 values that describe no file, while the setup carries a list of MD5s for its own file check. The plan says so when it sees such a list. Then:

    gitfurl cli install setup.exe --prefix mygame --accept-bad-index-crc --verify-md5-list

gitfurl reads the list from the setup's own data in memory (nothing is run or written for it), and checks each file it names by its path below the install folder (letter case and slashes ignored; when every path in the list starts with the same folder and leaving it out names more of the planned files, it is left out, and the plan says so) against its MD5 instead of the CRC-32. A file that does not match is removed, or kept and listed with `--keep-bad-file-crc`, as for a bad CRC-32; a file the list does not name is checked by its CRC-32. The result says "N of M files match the setup's own MD5 list", with how many written files it does not name and how many files it names were not written, so not verified.

**Answer Setup's questions in advance** (Inno Setup, run without its wizard).

    gitfurl cli install setup.exe --prefix mygame --create-prefix --unattended --type custom --components 'main,!music' --tasks '!desktopicon'

Quote a value with `!` so the shell leaves it alone. Without these options, gitfurl asks on a terminal: a number for the language and the setup type, `y` or `n` for each component and task. Enter keeps the script's default. Questions that Setup builds in its own code cannot be seen or answered.

**Unpack into another folder.**

    gitfurl cli install setup.exe --prefix mygame --dest 'C:\Apps\My Game'

The folder must be new and on the prefix's drive C:; in the window, use the Install folder row and **Browse…** in Options. On the native route gitfurl unpacks into it. On the Setup route it works only for Inno Setup installers: gitfurl passes it to Setup as `/DIR=`, and the plan's "Setup's choices" section shows `install folder: C:\Apps\My Game (your answer; Setup's default is …)`. See [The install folder](user-guide.md#the-install-folder).

**Add the setup's menu entries and registry values after a native unpack.**

    gitfurl cli install setup.exe --prefix mygame --apply-setup-entries

Native route only. The plan lists every value and menu entry, and every entry it skips with the reason. Whether a real program reads these entries has not been tested.

**Force Setup under Wine.**

    gitfurl cli install setup.exe --prefix mygame --route wine

**Use Proton.**

    gitfurl cli prefix create mygame --runtime proton --proton-path ~/Proton
    gitfurl cli install setup.exe --prefix mygame --runtime proton --proton-path ~/Proton

`--runtime proton` runs `umu-run`; `--proton-path` (or `PROTONPATH`) names a Proton folder you already have. umu-run downloads the Steam Linux Runtime on its first run unless it is there; gitfurl does not. With the automatic route, Proton takes the Setup route.

**Scan first.**

    gitfurl cli install setup.exe --prefix mygame --scan

A match stops the run; add `--allow-scan-hit` to go on anyway (a scan error always stops it). gitfurl never updates the ClamAV database. The scan covers the installer and the files beside it that run code (by extension, or an `MZ` header); the plan says how many files and bytes were left out as data. On the command line the scan stays opt-in: without `--scan` nothing is scanned, whatever the windows do (they start with the scan on when ClamAV's database is at most 7 days old), so existing scripts behave as before.

**Watch progress or the timeline.**

    gitfurl cli install setup.exe --prefix mygame --progress --timeline

Add `--progress-interval 3` for more frequent lines, and on the Setup route `--stall-after 120` for a note when nothing moves for two minutes.

**Read the last run.**

    gitfurl cli log mygame
    gitfurl cli log --all

**Delete a prefix.**

    gitfurl cli prefix delete mygame --dry-run
    gitfurl cli prefix delete mygame

**Add gitfurl to the menu.**

    gitfurl cli desktop-entry

`gitfurl cli desktop-entry --remove` takes it away again.

**Check my system.**

    gitfurl cli doctor

**Unpack the files only, into a prefix that exists.**

    gitfurl cli extract setup.exe --prefix mygame --dry-run
    gitfurl cli extract setup.exe --prefix mygame

### A full example: archives under other names, with wrong checksums

For an installer whose archives sit beside it under another name and carry wrong CRC-32 values, and which you trust:

    gitfurl cli install setup.exe --prefix mygame --create-prefix --link-names --accept-bad-index-crc --keep-bad-file-crc --apply-setup-entries

- `--prefix mygame --create-prefix`: a new dedicated prefix, made with `wineboot` first (no Mono or Gecko dialogs, Wine's menu builder off).
- `--link-names`: the archives count as the ones the setup names, so the automatic route can be native; no links are made on that route.
- `--accept-bad-index-crc`: the archives' indexes are read although their CRC-32 is wrong, with a warning.
- `--keep-bad-file-crc`: files whose CRC-32 does not match are kept and listed, not removed.
- `--apply-setup-entries`: after the unpack, the setup's registry values and menu entries that gitfurl can apply exactly are written.

Tested: this combination was run end to end in the sandbox (`tools/sandbox.sh`, no network) on 2026-11-27 on one approved test installer, with `--no-memory-limit` added because the sandbox has no user systemd; the exit status was 0. It was not run outside the sandbox or with the memory limit on, and it says nothing about other installers.


## Terminal plan preview from source

    PYTHONPATH=src python -m gitfurl tui /path/to/setup.exe

This shows the plan of `gitfurl cli install --dry-run` in the terminal, for each prefix you already have. It needs an interactive terminal and Python's `curses` module. Left and Right switch the prefix, Up and Down scroll, Q closes. It cannot approve or run anything; use the window or `gitfurl cli install` for that. It was tested from source only; whether the release program includes `curses` was not checked.
