# Failure hints: design and sources

This note explains how gitfurl picks the hints it shows when Setup fails under Wine
(`src/gitfurl/hints.py`), and where each sign comes from. The user guide has the table in
short form ("When Setup fails").

## What it does

After a Setup run that did not exit with status 0 (a failure, or a Stop), gitfurl reads the
end of two files it already kept: the run's log and, after an unattended run, the copy of
Setup's own log. It splits them into four sources:

- Wine's output: the lines of the run's log after its header that do not start with "--- ";
- gitfurl's notes: the lines of the run's log that start with "--- " (the Stop, Setup's exit
  status in words, the memory diagnostics);
- Setup's log: each line of the kept copy, without its time stamp;
- Setup's message boxes: the indented text under a "Message box (...):" entry, or a
  "suppressed message box (...):" entry, in that copy. This is the same text gitfurl already
  reads to show Setup's questions.

Each signature names the sources it is looked for in and one regular expression. The first
three matches, in the table's order, one per sign and value (a DLL's name, an error code),
become hints. Each hint is one line in gitfurl's own words and one next step. The matched line
is kept for Details only: printable characters only, at most 240 of them, the prefix's path
removed, `C:\...` shown as `drive_c/...`, and other absolute paths cut to their last part.

## Rules

- Advice only. Nothing is run, changed or deleted, and the run's outcome, exit status,
  cleanup and disc image steps do not depend on the hints.
- Narrow patterns. A sign must be a fixed text, either from Wine, from the setup framework's
  own messages or from gitfurl itself, anchored where possible, with a number checked where it
  matters. A near miss (another code, another log level, another message) must not match;
  each has a test.
- Nothing from the installer beyond the matched line. The hint's text uses fixed words, plus a
  DLL file name or an error code taken from the match. The support report shows only the
  fixed words, after its usual scrubbing.
- No repeat of the memory diagnostics. The memory signs read the notes gitfurl already writes
  (the memory limit's report and the count of Wine's allocation errors); they do not count
  anything again.
- Bounded reads. At most the last 4 MiB of each file, opened without following links, regular
  files only. Any error gives no hints, never a failure.

## Signatures and their sources

Sources were read on 2026-12-02.

### stopped
- Sign: gitfurl's note "cancelled by user (process exit status N)".
- Source: gitfurl writes this line itself when you press Stop (`runner.execute`).
- Next step: run Setup again in a new prefix when you are ready.

### setup-cancelled
- Sign: gitfurl's note on the setup framework's exit status 2 or 5 ("... exit status 2: ..."
  or "... exit status 5: ...", written only after an unattended run).
- Source: gitfurl's own line (`unattended.UnattendedReport.lines`), from the setup framework's
  documented exit codes ("Setup Exit Codes"): 2 means cancelled before the installation
  started; 5 means cancelled while it ran, or an error answered with Abort.
- Next step: if you did not cancel, read the error before it in Setup's own log.

### disk-full
- Sign: "failed; code 112." or "failed; code 39." in Setup's log or a message box.
- Source: the setup framework's message file (`Default.isl`, message
  `ErrorFunctionFailedWithMessage`: "%1 failed; code %2.%n%3"); Windows' system error codes
  112 (`ERROR_DISK_FULL`) and 39 (`ERROR_HANDLE_DISK_FULL`); Wine's own text for both is
  "Disk full." (`dlls/kernelbase/winerror.mc`). The pattern needs the full stop after the
  number, so code 1120 does not match.
- Next step: free space on the drive that holds the prefix.

### disk-space-warning
- Sign: a line that starts "Setup requires at least N KB of free space to install, but the
  selected drive only has N KB available."
- Source: the same message file, message `DiskSpaceWarning`.
- Next step: as for disk-full.

### unpack-error
- Sign: "NAME.dll returned an error code: -N" in Setup's log or a message box, where -N is one
  of the codes below. The text is the one an archive helper DLL shows when the archive
  library it calls returns an error; that helper's own source is not public, so only the
  fixed part "dll returned an error code: " and the number are matched, and the number's
  meaning is taken from the archive library's public source. That the helper passes the
  library's codes on unchanged is an assumption (it cannot be checked without its source),
  so each hint says what the code *usually* means.
- Source of the codes: the archive library's public source, the error-code list in
  `Compression/Common.h` (later trees) and `Compression/Compression.h` (an older tree, which
  stops at -11), and where the library returns each code: `CHECK(..._ERRCODE_READ, ...)` on
  failed opens, reads and seeks of a file being read; `..._ERRCODE_WRITE` on failed opens and
  writes of a file being written; `..._ERRCODE_NOT_ENOUGH_MEMORY` on a failed allocation;
  `..._ERRCODE_BAD_CRC` in its extraction code (`ArcProcess.h`) when an extracted file fails its CRC check;
  `..._ERRCODE_BAD_HEADERS` in `ArcStructure.h` when the archive's control blocks fail
  their checks.

| Code | Library meaning | Hint | Next step |
|---|---|---|---|
| -5 | can't allocate memory needed for (de)compression | out of memory | close other programs; try with the memory limit off |
| -6 | error when reading data (also a file that cannot be opened for reading) | a part may be missing or unreadable | check that every part is in the installer's folder and readable |
| -7 | data can't be decompressed | damaged data | check the files (their source's checksums or the setup's own MD5 list), or copy them again |
| -11 | error when writing data (also a file that cannot be opened for writing) | the drive may be full | free space on the prefix's drive |
| -12 | file failed CRC check | damaged data | as for -7 |
| -14 | archive headers are corrupted | damaged or incomplete part | as for -7 |

Codes left out, and why:

| Code | Library meaning | Why no hint |
|---|---|---|
| -1 | some error when (de)compressing | general: also used for failed internal checks, so no single cause or step can be named |
| -2 | invalid compression method or parameters | a problem of the installer itself; no step the user can take |
| -3 | built for decompression only | cannot happen when unpacking |
| -4 | output block too small | internal to the library |
| -8 | requested feature isn't supported | a problem of the installer itself |
| -9 | required part of data was already decompressed | internal to the library |
| -10 | operation terminated by user | a cancel; the stopped and setup-cancelled signs cover cancels |
| -13 | password or key file failed its check | out of gitfurl's scope |
| -15 | implementation error | a bug in the library; no step |

### memory-limit
- Sign: gitfurl's note "Memory limit: the run hit its hard memory limit ...".
- Source: gitfurl's own report (`memlimit.MemoryReport.lines`), written when the run's own
  `memory.events` counted an out-of-memory stop or systemd reported `Result=oom-kill`.
- Next step: close other programs, then run again with "Limit memory" off.

### wine-memory
- Sign: gitfurl's note "Wine reported N virtual memory allocation failure(s) ...".
- Source: gitfurl's own count (`runner._wine_allocation_failures`) of Wine's message
  `err:virtual:allocate_virtual_memory out of memory for allocation` in the last 2 MiB of the
  run's output. As the note itself says, this can be address space rather than physical
  memory, and it does not prove that it is why Setup ended; the hint says "may be why".
- Next step: close other programs and run again; try with "Limit memory" off if it was on.

### missing-dll
- Sign: Wine's `err:module:import_dll Library NAME.dll (which is needed by ...) not found`,
  with or without Wine's process and thread ids in front, and the older short form without
  the part in brackets. Only `err:` lines, only names ending in `.dll`, and only "not found":
  Wine's other message there, "Loading library ... failed (error ...)", has another cause
  (often a 32-bit and 64-bit mix) and gets no hint.
- Source: Wine's loader, `dlls/ntdll/loader.c`, `import_dll()`:
  `ERR("Library %s (which is needed by %s) not found\n", ...)` when the status is
  `STATUS_DLL_NOT_FOUND`.
- Hint: names the DLL file only (never a product), and says it is usually part of a Windows
  runtime library that is not in the prefix.
- Next step: run the installer of the runtime that provides that DLL in the prefix. gitfurl
  has no step that installs runtimes, and it does not find or download them.

## Where the hints show

- The booklet window, under the result: "What probably went wrong", at most three hints, each
  with "Next: ..." and a Details link with the matched line.
- `gitfurl cli install`, after a non-zero exit or a Stop: the same hints with the matched
  line. `--json` has no hints: it works only with `--dry-run`, before anything runs.
- The support report: "likely causes", fixed words only, for a run whose exit status is not 0.

## Considered, not added

- **A "Setup seems stalled" hint.** Outside Setup runs (2026-12-03 to 2026-12-07, Inno Setup 5.5.1.ee2 and 6.0.5) put the archive unpack in different places: some before "Starting the installation process" (25 and 60 minutes before it in two logs), others after "Installation process succeeded" and before the Run entries (from about 2 minutes to 6 hours). The setup's own window often does not change while it unpacks. No time limit or log position tells a slow unpack from a stuck one, so there is no such hint; files appearing in the destination is the better sign of progress.
- **A hint for a missing post-install program.** Several setups end with Run entries for optional programs that are not shipped ("CreateProcess failed; code 2", File not found). Setup answers its own message box with OK and the install still succeeds, so this is not a failure and gets no hint.

## Not tested

The patterns were checked against synthetic lines made from the sources above. No real Setup
run, real Wine output or real archive helper message was used; whether a given installer's
helper uses exactly this wording is not verified.
