# Development

Python 3.11 or newer. The one runtime dependency is PySide6's Essentials part (`PySide6-Essentials` in `pyproject.toml`), for the booklet window; without it gitfurl opens the classic window, which needs tkinter. `nix develop` provides tkinter, plus pytest, ruff, bubblewrap and Xvfb for a headless window check; `nix develop .#qt` has PySide6.

    pip install -e . 'pytest==9.2.0' 'ruff==0.11.13'   # needs network; ask first
    PYTHONPATH=src python -m pytest -q
    ruff check .

Tests use temporary directories and mocked subprocess calls. They need no Wine, no network and no real installer. Do not use a real installer or game file for development.

CI also fails if a tracked file is an installer, archive or key, or is over 1 MiB. A pre-commit hook in `.githooks/` blocks installers, archives, keys and files over 1 MiB. Enable it with `git config core.hooksPath .githooks`.

## Repository layout
The [code map](code-map.md) shows how the modules, entry points, tests and CI jobs fit together.
```
src/gitfurl/   the app, command line and core
tests/         mock-based tests (no Wine, no network, no installers)
docs/          user guide, scope, status, testing, architecture, code map, design, development
native/        gitfurl-codecs: the optional native decoder module (Rust, PyO3)
tools/         sandbox wrapper, artwork generator, native module build, FreeArc check,
               benchmark, fuzz and footer-probe tools, container smoke test
assets/        banner, icon, favicon, social preview
.github/       CI and issue forms
```

## Nix application package

`nix build .#gitfurl` (also the default package) builds the Python application and copies the native decoder extension into the installed `gitfurl` package. `nix run .` launches it. Wine, Proton/umu-run and optional tools are not bundled and must be available separately on PATH. `nix build .#codecs` still builds just the decoder module.

    nix flake check               # builds the application and checks the installed CLI, codecs and desktop files
    nix run . -- cli doctor       # should report native decoders: cm, rolz, tor, grzip, mpz, bz3

The application package does not replace the full Python and Rust test suites in CI. No installer is run by the flake check.

## The native decoder module (optional)
The cm stage of FreeArc extraction is decoded by `gitfurl._codecs`, a Rust extension in `native/gitfurl-codecs` (edition 2021, PyO3 with the stable ABI for Python 3.11 and newer, built with maturin). gitfurl itself stays pure Python and installs without Rust; the release workflow builds the module (pinned Rust and maturin, `cargo test --locked`, `tools/build_codecs.sh`) and PyInstaller bundles it into the single-file program, whose smoke test checks that `gitfurl cli doctor` names each of cm, rolz, tor, grzip, mpz and bz3 on its "native decoders:" line (the flake check does the same). Without the module the cm stage is refused with "the cm stage needs gitfurl's native decoder module, which is not installed", and everything else works as before. The rolz stage uses the module's port of `farc_rolz.py` (`src/rolz/`) when the module has it (`farc_codecs.rolz_native()`), and `farc_rolz.py` otherwise; the Python decoder stays the reference, and `tests/test_farc_rolz_native.py` checks that both give the same bytes or the same refusal text for every stream the rolz tests build. When you change one decoder, change the other the same way. The decoder modules forbid `unsafe`; only the Python bindings (`src/py.rs`, the `python` feature) use PyO3's, and `src/lz4.rs` and `src/bz3.rs` use it for their calls into the vendored C libraries, LZ4 1.8.3 (`vendor/lz4-1.8.3/`) and bzip3 1.5.5 (`vendor/bzip3-1.5.5/`), both compiled by `build.rs` with the `cc` crate, so building the module needs a C compiler. The bz3 stage's committed fixtures (`tests/fixtures/bz3/`) are written by the ignored Rust test `bz3::tests::write_fixtures` with bzip3's own encoder from inputs it generates (the command is in the fixtures' `index.json`); CI never runs a bzip3 program.

    nix develop .#native -c sh tools/build_codecs.sh   # builds the wheel, puts gitfurl/_codecs.abi3.so into src/
    nix build .#codecs                                 # or: the module as a Nix package (nixpkgs' python3)

Without Nix: a Rust toolchain (CI pins 1.99.1) and `pip install maturin==1.16.0`, then `sh tools/build_codecs.sh`. The built `.so` in `src/gitfurl/` is ignored by git. The crate's own checks, from `native/gitfurl-codecs`:

    cargo fmt --check
    cargo clippy --locked --all-targets -- -D warnings
    cargo clippy --locked --features python --all-targets -- -D warnings
    cargo test --locked

CI runs these in its `native` job, builds the module and runs the Python suite with it. Keep local builds to a few threads (`CARGO_BUILD_JOBS=4`, `nice -n 19`). `examples/cmcheck.rs` is a manual checksum tool for the real-data check in [testing.md](testing.md): it prints CRC-32s and SHA-256s and writes no decoded data.

## FreeArc footer diagnostics

When an archive you own is not recognised, this prints a short report about its end:

    PYTHONPATH=src python tools/probe_farc_footer.py /path/to/archive.bin

- It reads at most the last 64 KiB of each regular file, does not follow symbolic links and extracts nothing.
- It prints one JSON line per archive: signature counts, which possible footer descriptors at the end have a matching or wrong CRC, and how far back the nearest earlier matching descriptor is.
- It prints no paths, names, raw bytes, method text or CRC values. Still read the output before you share it.
- A matching descriptor CRC says nothing about the blocks, the directory or the files. The normal reader still looks only in the last 4096 bytes and does not accept earlier descriptors.

## CI
`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests. Actions are pinned by full commit SHA, Python tools by exact version (`pytest==9.2.0`, `ruff==0.11.13`, `PySide6_Essentials==6.12.0`), Rust by toolchain version, and downloaded binaries by SHA-256.

The `qt` job runs every `tests/test_qt_*.py` with PySide6 installed (only the `PySide6_Essentials` wheel, which has every module the window uses), on Python 3.11 and 3.12, with `QT_QPA_PLATFORM=offscreen`. One fallback test uses `xvfb-run` and tkinter to open the real classic window. Those tests skip without PySide6, so the job imports PySide6 first and fails if pytest reports any skipped test. For a local run with no skips, put `xvfb-run` on PATH in the Qt shell. Locally: `nix develop .#qt -c env PYTHONPATH=src python -m pytest -q tests/test_qt_*.py`.

Apt packages are not pinned to exact versions. The hosted Ubuntu images are updated often, and the Ubuntu archive keeps only the newest build of a package in its `-updates` and `-security` pockets, so a pinned version stops installing at the next security update. Instead each `apt-get install` names an explicit package list with `--no-install-recommends`, and the next line prints the installed versions (`dpkg-query -W`) into the job log. The `qt` job runs on `ubuntu-24.04` rather than `ubuntu-latest` because its package names (`libglib2.0-0t64`) belong to that release.

### Local runs that differ from CI

Two tests fail in `nix develop` (2026-12-07, nixpkgs with Python 3.14) and pass on CI (Python 3.11 and 3.12). Neither failure is a gitfurl fault:

- `tests/test_cli_completions.py::test_bash_completes_subcommands_choices_and_prefixes`: `nix develop` puts the build environment's non-interactive bash first on PATH, and that bash has no programmable completion (`compgen: command not found`), so every completion comes back empty. Run that test with the system's interactive bash on PATH instead.
- `tests/test_prefsfile.py::test_missing_damaged_large_or_special_files_read_as_none`: Python 3.14 limits recursion in C code by stack size, not by the recursion limit, so `json.loads` of 10,000 nested arrays succeeds there (about 200,000 levels still raise `RecursionError`). `read_json` then returns a list instead of `None`; every caller accepts only a dict, so a settings file like that is still ignored.

The release program and CI use Python 3.11 and 3.12. Compare a local failure with CI on the same commit before treating it as a regression.

## Release build dry run
`.github/workflows/release.yml` builds the single-file program. A pushed `v*` tag builds it and attaches it to a draft release; started by hand, it is a build-only dry run:

    gh workflow run release.yml --ref main

The dry run runs the same steps as a release build (lint, tests, `cargo test --locked`, the native module, PyInstaller, the smoke test with `cli doctor`, `--qt-selftest` offscreen, and both windows under Xvfb: `--classic` and the default) and uploads one workflow artifact, `gitfurl-linux-x86_64`, holding:
- `gitfurl-main-linux-x86_64`: the program (named after the ref; slashes in a branch name become `-`);
- `THIRD_PARTY.md`: the third-party notices;
- `BUNDLED.txt`: what PyInstaller put into the program (`pyi-archive_viewer -l -r -b`), with the runner image and the CPython, OpenSSL, SQLite, zlib, expat and Tcl/Tk versions the runner's CPython reports;
- `SHA256SUMS`: checksums of those three files.

It creates no release, tag, draft or attestation, and so does not start the notify workflow; the draft-release job runs only when `github.event_name` is `push`, even if the run is started on a tag. Fetch the artifact with `gh run download RUN_ID -n gitfurl-linux-x86_64`. A release gets the same four files as assets. When `BUNDLED.txt` lists a library that `THIRD_PARTY.md` does not name, add it there before the release.

For a pushed version tag, the `attest` job (only `id-token: write` and `attestations: write`) runs `actions/attest-build-provenance` on the four files before the draft is made: a signed SLSA build provenance attestation for each, stored with the repository. Check a downloaded file with `gh attestation verify FILE --repo undecuple/gitfurl --signer-workflow undecuple/gitfurl/.github/workflows/release.yml` (see the README).

What goes into the program is set by `packaging/gitfurl.spec` (`pyinstaller --noconfirm packaging/gitfurl.spec`): the Qt (booklet) window, which is the default, when PySide6 is installed in the build environment (the release build installs it), the Tk (classic) window, the native module, the fonts, the icon and the house pictures in `src/gitfurl/art/`. Of Qt it keeps QtCore, QtGui, QtWidgets and QtSvg, the xcb and offscreen platform plugins and the plugins and libraries those need; Qml, Quick, WebEngine, Multimedia, Network, the Wayland and EGLFS plugins and the rest are left out, and the workflow fails if `BUNDLED.txt` lists them. In the smoke test, `gitfurl --qt-selftest` (a hidden flag, not in `--help`) builds the Qt window with `QT_QPA_PLATFORM=offscreen`, checks that the six house pictures, Open Sans and the xcb plugin load, and exits 0, or 1 naming what is missing; then, under Xvfb, `gitfurl --classic` (the Tk window) and plain `gitfurl` (the Qt window, the default) must each stay open for 6 seconds, and plain `gitfurl` must not have printed the line that says it opened the classic window instead.

The Python tools and libraries the build installs (pytest, ruff, PyInstaller, maturin, PySide6's Essentials wheel and their dependencies) are pinned with PyPI's SHA-256 hashes in `packaging/release-requirements.txt` and installed with `pip install --require-hashes --only-binary :all: --no-deps`. To change one, edit `packaging/release-requirements.in` and regenerate the file with the `uv pip compile` command at its top. The Debian packages (Xvfb, Tk and the libraries Qt's xcb plugin links) come from the runner's signed Ubuntu archive and are not pinned to versions: Ubuntu removes superseded versions, so a pin would break later builds. `BUNDLED.txt` records the versions each build used. The Rust toolchain is pinned by version (1.99.1); rustup checks each component against the SHA-256 in that release's channel manifest, and the crates are checked against `Cargo.lock` (`--locked`). CPython comes from actions/setup-python (the action is pinned by commit; it uses the newest 3.12 in the runner's tool cache, or downloads one, without a hash pinned here). The workflow downloads no other programs. The Essentials wheel is used instead of the `PySide6` package, which would also download Addons, WebEngine and Pdf. The PySide6 6.12 wheels are built for glibc 2.34 or later (`manylinux_2_34`), so the Qt window needs that too; the Tk window does not load Qt.

### Reproducibility
The build steps run with `SOURCE_DATE_EPOCH` set to the commit's time (`git log -1 --format=%ct`) and `PYTHONHASHSEED=0`, and `packaging/gitfurl.spec` sorts the files it hands to PyInstaller by their path in the program; `BUNDLED.txt` records the commit and both values. What has been checked, and what has not:
- On 2026-12-01, two local builds of `packaging/gitfurl.spec` on one NixOS machine (Python 3.12.15 from uv, the hash-pinned tools, the same native module, separate work folders) gave byte-identical programs. A build without the two variables gave the same bytes too, so on that machine PyInstaller was already deterministic; the variables are there so that the outcome does not depend on it. Not repeated with PyInstaller 6.22.3, which main pins since #201.
- Earlier, two release workflow runs at the same commit (v1.5.0, see [testing.md](testing.md)) produced the same program bytes, before the Qt window was added.
- The v1.7.0 release workflow used these settings and ran the [release smoke checks](testing.md#v170-release-build-2026-12-02-utc); the v1.8.0 and v1.8.1 runs used the same workflow.
- Still unverified: an independent rebuild comparison for v1.7.0, a rebuild on another machine or another runner image, and whether the native module (`cargo`, `maturin`) gives the same bytes in two builds.
- Not reproducible in general: the runner's CPython (actions/setup-python's 3.12 build), the Debian libraries and the runner image change over time and are copied into the program, so a later rebuild of the same commit can differ. To compare, run the build-only dry run on the same commit soon after a release and compare its `SHA256SUMS` with the release's. The program is not claimed to be bit-for-bit reproducible.

## Running an installer in a sandbox
This wrapper is a manual script, **tested on NixOS only**: it binds `/nix` and `/run/current-system` and exits on other systems. It is not part of the app. It sets no `DISPLAY`, so a graphical installer opens no window unless you start Xvfb inside it. With `SANDBOX_ETC=1` it also exposes `/etc/passwd`, `/etc/group`, `/etc/hosts`, `/etc/machine-id`, `/etc/zoneinfo` and `/sys` read-only, which weakens the "empty home" idea.

`tools/sandbox.sh INSTALLER_DIR WORKDIR command...` runs a command in bubblewrap with the network off, an empty home folder and the installer folder read-only at `/installer`. Only `WORKDIR` (at `/work`) is writable; delete it afterwards. It starts no display; for a graphical installer, start Xvfb inside the command (see the `wine` dev shell, which has Xvfb). `SANDBOX_ETC=1` adds read-only `/etc` files and `/sys`, which umu-launcher and Proton's container need.

Use only installers you are authorised to use. Do not copy logs, screenshots or output from such a run off the machine.

## Assets
`tools/make_manual_assets.py` writes the banner, the social preview, the icon SVG and Project Facts; `tools/make_assets.py` is a wrapper that runs the same generator. Commands, options and rules are in [design-system.md](design-system.md#artwork). `--png` renders the icon sizes, `src/gitfurl/icon.png` (the window and menu-entry icon, 64 pixels) and the favicon with resvg 0.50.0 and ImageMagick from PATH.

## Decoder correctness and timing

`tools/check_farc_block.py` decodes one stored data block and compares it with a size, CRC-32 and SHA-256 you got elsewhere. Use a block you are authorised to use, and reference values from an independent decoder, not from gitfurl. (The cm and rolz vector tests in [testing.md](testing.md) are separate.)

    PYTHONPATH=src python tools/check_farc_block.py "$LOCAL_FILE" \
        --method "$METHOD" --offset "$OFFSET" --packed-size "$PACKED_SIZE" \
        --size "$DECODED_SIZE" --crc32 "$REFERENCE_CRC" --sha256 "$REFERENCE_SHA" \
        --repeat 3

- It reads one regular file (not through a symbolic link), checks the block's bounds, decodes with the normal streaming decoder and hashes the output without saving it.
- Size and both checksums must match; otherwise the exit status is not 0.
- It prints wall and CPU time, the median decoded MiB/s and the planned decoder memory (not the real peak memory). It prints no file names, decoded bytes or checksums. Keep your reference values private.
- `--memory-mib` (default 768) caps the decoder plan; it is an estimate, not a process limit. For untrusted or large input, run it in a separate process with real time and memory limits. The tool is not a sandbox and does not check a whole archive.
- `--backend both` (a single rolz stage) runs the Python and the native decoder against the same reference; both must be installed and pass. `--threads 1` to `4` (a single cm stage) sets how many jobs run at once; raise `--memory-mib` to match.

Baselines without external files:

    PYTHONPATH=src:tests python tools/bench_farc_synthetic.py lzma --kib 1024
    PYTHONPATH=src:tests python tools/bench_farc_synthetic.py rolz --backend python
    PYTHONPATH=src:tests python tools/bench_farc_synthetic.py rolz --backend both
    PYTHONPATH=src:tests python tools/bench_farc_synthetic.py cm --kib 8192 --threads 1
    PYTHONPATH=src:tests python tools/bench_farc_synthetic.py cm --kib 8192 --threads 2 --memory-mib 1200

- The last three need the native module.
- The synthetic rolz records hold literals only, and the cm streams hold stored segments. They test the wiring and streaming, not real compressed data. Building the input is not timed.
- Compare medians only on the same machine, with the same block, chunk size, build profile and a warm cache. These numbers say nothing about real installers.
