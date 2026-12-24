# Scope

Status: early release (1.8.1). Whether a particular installer works is not known. Planned support is not tested support.

## Problem
Some Windows installers are hard to run on Linux. Gitfurl helps you run an installer you already have, in a dedicated Wine prefix, with settings you can inspect, and keeps local logs.

## Basic journey
1. Check the system (`gitfurl cli doctor`).
2. Choose a local installer.
3. Preview the command and the prefix (`--dry-run`).
4. Create a dedicated prefix, after approval.
5. Start the installer, after approval.
6. Read the exit status and the local logs.

## In scope
Local installer files supplied by the user, Wine detection, dedicated prefixes, launch settings you can inspect, local logs.

## Two routes: native and Wine/Proton
`gitfurl cli install` picks the route itself and says why, in the dry run and before the approval. The window picks it the same way.

**Native route.** Gitfurl picks it when all of these hold:
- the installer is Inno Setup, or is itself a FreeArc archive;
- every FreeArc archive beside it reads cleanly, uses supported methods, and holds only names gitfurl can write safely;
- for the automatic choice: the archives are linked to the installer (its setup script names them all, or they share its name), and no Setup-only option was given.

Setup is then not run at all. Wine only creates the prefix, if asked. Gitfurl unpacks the archives into `C:\Games\PREFIX` by default, or into the new folder selected with `--dest`. The plan lists what is skipped by default, including Setup's own files, shortcuts, registry entries, redistributables and script. With `--apply-setup-entries`, gitfurl can apply supported registry entries and shortcuts after unpacking. The run needs one approval of a plan that shows every step. It unpacks only into a new folder in a dedicated prefix, never runs the installer or any extraction tool, and is described as "files extracted", never "installed".

**Wine/Proton route.** In every other case, with the reason (for example "a method gitfurl does not handle", or an archive whose checksums do not match).

**Overrides.** `--route native|wine` overrides the choice. `--route native` refuses, with the reason and nothing run, when the native route is not possible. In the window, the "Run Setup instead" switch (off by default) asks for Wine/Proton. `gitfurl cli extract` stays as a files-only command into an existing prefix.

**What the plan preview reads.** Installer headers, the first 4 bytes of a few large files beside the installer, and, for a FreeArc archive, its own index (the list of files). All of it read-only.

## Decoders
- Native extraction covers FreeArc data that uses `storing`, `lzma`, `exe`, `x86`, `delta`, `rep`, `4x4` (with `lzma` or `tor` inside), `srep`, `cm`, `rolz`, `tor`, `grzip`, `bz3`, `precomp` or `mpz`, alone or chained. `cm` and `rolz` are restricted to the last method of a chain and `precomp` and `mpz` are restricted to the first.
- `cm`, `tor`, `grzip`, `bz3`, `precomp` and `mpz` need the optional native module. The Linux x86-64 release has bundled the module since v1.5.0. Since v1.7.0 it supplies `cm`, `rolz`, `tor`, `grzip`, `mpz`, `bz3` and the LZ4 support for precomp.
- The decoders are gitfurl's own (Python's `lzma` for lzma). Most were written from behaviour-only specifications: the people who wrote those decoders did not read the original sources. The precomp stage's reader was written from an openly licensed source (option 1 below). `bz3` is bzip3's published file format, decoded by bzip3's own library (release 1.5.5, LGPL-3.0, vendored unchanged in the native module; option 1 below). The mpz stage (a lossless recompressor of MP3 files, called "the mpz method" here) was written under the clean room of option 2: its specification was written from static reading of the method and from runs, in the sandbox with no network, on synthetic MP3 files made for the purpose; its decoder was written from that specification and its test vectors only. It rebuilds each MP3 file exactly, writing its Huffman codes with the public ISO/IEC 11172-3 tables (taken from LAME, LGPL; see `THIRD_PARTY.md`). No extraction program is run, and no plugin or library from an installer is ever loaded.
- **Exact recompression, for one purpose only.** Some archives store compressed pieces of their files decompressed, together with how each piece was compressed (a precompressed stream). To give back the original files, gitfurl may compress such a piece again, and only then: only to rebuild a precompressed stream that the archive's own data describes, piece by piece, as that data says; only with open codecs (today LZ4 1.8.3, BSD licence, in the native module); never with a closed codec. Each rebuilt piece must come out at exactly its recorded size, and every file is checked as every extracted file is. Nothing else is ever compressed.
- Encrypted archives and all other methods are refused. A method without a usable source (below) stays "a method gitfurl does not handle", and the route is Wine/Proton.

**Where a decoder may come from**, in this order:
1. A published format description, or an openly licensed reference decoder.
2. If there is neither: reverse engineering of the decoder, for interoperability only, under a two-party clean room:
   - One person or agent reads the program and writes a behaviour-only specification, with no code from it.
   - A different person or agent, who never saw the program or the notes, writes the decoder from that specification and its test vectors.
   - Only a copy the user already has is used. The program is examined statically first. If that is not enough, it may be run only in gitfurl's sandbox with no network, to observe its decoder. Any output it decodes is deleted; only sizes and checksums are recorded.
   - Nothing from the program (code, tables copied as code, or binaries) goes into the repository.
   - This never covers encryption, keys, licence or activation checks, or copy protection.

The out-of-scope list below still applies.

## Out of scope
Searching for or downloading installers or games, bundled installers or assets, keys, cracks, DRM removal, activation bypasses, reverse engineering of encryption, keys, licence or activation checks or copy protection, automatic package installs or sudo, changes to an existing prefix without approval, telemetry, uploads, background network access. Nothing here is a claim that any use is lawful. Users must be authorised to use the software they run.

## Safety and threat model
- A Wine prefix is not a security sandbox. An installer can reach every file the current user can reach.
- Installer names, contents and logs are untrusted data.
- Subprocesses get argument lists, never a shell string. Environment overrides apply to the child only.
- Logs stay local and may contain user names and paths.

## Milestones
- M0: scaffolding and this document. Done when the package imports and `docs/` exists.
- M1: `doctor` and an `install --dry-run` without side effects. Done when the mocked tests pass and a dry run creates and runs nothing.
- M2: explicit creation of dedicated prefixes. Tested with mocks and with Wine in the sandbox.
- M3: installer execution, local logs, exit-status handling. Tested with mocks and with synthetic installers under Wine.
- M4: compatibility testing started with authorised test material. See the [run evidence and limits](testing.md).

## Limitations and open questions
- Wine was not available when M1 was written, so `doctor` was first tested with mocks only.
- Interfaces: the window (the booklet window, PySide6; the classic window, tkinter), the command line (`gitfurl cli`), and a [terminal plan preview](cli.md#terminal-plan-preview-from-source) (`gitfurl tui`).
- Licence: GPL-3.0-or-later.
