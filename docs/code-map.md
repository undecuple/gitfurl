# Code map

A map of the source for people changing it: layers, which module uses which, the main control and data flows, the entry points, and which tests and CI jobs cover what. The per-module details are in [architecture.md](architecture.md); this page is the overview. What happens to an installer, stage by stage, is in [pipeline.md](pipeline.md); every command and option is in [cli.md](cli.md). The diagrams are Mermaid (GitHub draws them).

Checked against `main` at da4bf14 (2026-11-30): the module list, the import graph, the entry points, the test files and the CI jobs. The import graph was read from the source with Python's `ast` module, so it lists every `from gitfurl… import` in each file, including imports inside functions. The function names in the flow diagrams were checked to exist; the flows themselves were last traced step by step at 0a8237ce (2026-11-27).

## Layers

```mermaid
flowchart TB
  subgraph entry["Entry"]
    main["__main__.py"] --> app["app.py"]
  end
  subgraph ui["Interfaces"]
    qt["qt/window.py (booklet, default)"]
    gui["gui.py (classic)"]
    cli["cli.py (gitfurl cli …)"]
    tui["tui.py (gitfurl tui: dry-run preview only)"]
    widgets["widgets.py · theme.py · pixelfont.py · fonts_local.py · viewprefs.py · installprefs.py · prefsfile.py"]
    pages["i18n.py · assembly_art.py · build_progress.py · choices_panel.py"]
    report["report.py (scrubbed support report)"]
    results["approval.py (the run approval) · summary.py (What happened)"]
  end
  subgraph plan["Read-only: detect and plan (nothing runs, nothing is written)"]
    detect["detect.py"]
    inno["inno.py (reader)"]
    farc["farc.py (index reader)"]
    route["route.py: choose_route()"]
    links["namelinks.propose_for()"]
    entries["setup_entries.plan_setup_entries()"]
    preflight["preflight.py"]
    doctor["doctor.py"]
    survey["survey.py: a dry run of every installer in a folder"]
    builders["runner.build_plan() · portable.py · unattended.py · scan.build_scan_plan() · memlimit.compute_budget()"]
    choices["setup_choices.py: Setup's questions (inno.choices()), asked or shown"]
  end
  subgraph run["After approval: run or unpack"]
    runner["runner.py: run_tracked() → run_with_prefix() → execute()"]
    native["route.run_native() → extract.extract()"]
    innox["inno.extract_inno_files()"]
    codecs["farc_codecs.py · farc_rolz.py"]
    rust["gitfurl._codecs (optional, native/gitfurl-codecs: cm, rolz, tor, grzip, mpz, bz3)"]
    prefixes["prefixes.py"]
    staging["namelinks.Staging (links for Setup)"]
    apply["setup_entries.apply_entries()"]
    progress["progress.py · windows.py · activity.py · setupprompt.py"]
    changes["changes.py · cleanup.py · discdelete.py · prefix_delete.py · desktop.py"]
  end
  subgraph shared["Shared helpers"]
    procgroup["procgroup.py"]
    safety["safety.py"]
    timeline["timeline.py (the run's timeline)"]
  end
  app --> qt & gui & cli & tui
  qt -.->|Qt cannot load or start| gui
  qt --> planview["planview.py (shared plan and run text)"]
  gui --> planview
  tui --> cli
  gui --> widgets & pages & results
  cli --> results
  ui --> plan
  ui --> run
  codecs -.->|when built| rust
  run --> shared
```

- **Entry**: `app.main()` opens a window with no arguments, `--classic` or `--qt` (`app.choose()`: the argument, then `GITFURL_UI`, then the saved Window setting, then the booklet window; `app.open_booklet()` falls back to the classic window when Qt cannot load or start; the classic window is deprecated: `app.open_classic` prints `app.deprecated_line()`, the words of `viewprefs.CLASSIC_DEPRECATED`, on stderr, `gui.py` shows `viewprefs.classic_notice()` on the Library page, and it is removed only after the booklet window has been used on a real desktop), hands `cli …` to `cli.main()` and `tui …` to `tui.main()`, prints a short usage for `-h` or `--help`, and refuses anything else with status 2.
- **Interfaces**: the window and the command line call the same core. Logic in `gui.py` that can be tested without a display is kept in plain functions (`describe_plan`, `plan_checklist`, `window_route_text`, …). The language texts, the artwork and the Setup choices card (`pages` above) only arrange and draw; none of them approves or starts a run. `approval.ask()` is the window's approval dialog: a short summary above the full plan, with Cancel as the default. `summary.py` turns a recorded result into three plain lines (what happened, where the files are, what to do next) for the window's end panel and the command line's end text. `hints.py` adds, after a failed or stopped Setup run, up to three plain hints (what probably went wrong and one next step each) matched in logs gitfurl already kept; see [failure-hints.md](failure-hints.md). Neither starts anything. `tui.py` runs `cli.main()` with `install --dry-run` and shows its output.
- **Read-only layer**: reads file headers, archive indexes, the setup's header and `/proc`, and builds plans. It starts no process except the read-only probes in `doctor.py`, `memlimit.availability()` and, for the database date, `scan.database_info()`.
- **Run layer**: anything that starts Wine, `wineboot`, `clamscan`, `bwrap` or `systemd-run`, writes into a prefix, writes the setup's entries, makes a staging folder, or deletes a prefix; also the read-only `xwininfo` and `xprop` probes in `windows.py`, used only for the stall and crash notes, and `xdotool` in `setupprompt.py`, which presses a key in Setup's message box only with the answer you chose. It is reached only after the approval that shows the plan.
- **Native module**: `gitfurl._codecs` is optional. `farc_codecs.py` imports it at the top inside `try`/`except ImportError`; without it the cm, tor, grzip, bz3, precomp and mpz stages are refused when the plan is made (the plan then says which methods need it), and rolz uses the pure-Python `farc_rolz.py`.

## Module dependencies

Arrows point from a module to the modules it imports. Modules with no gitfurl imports: `changes`, `cleanup`, `desktop`, `farc_rolz`, `fonts_local`, `i18n`, `memlimit`, `pixelfont`, `preflight`, `prefsfile`, `procgroup`, `safety`, `theme`, `xtool` (the precomp stream reader; `farc_codecs` imports it). `cli`, `gui` and `report` also import the package itself (`from gitfurl import __version__`).

```mermaid
flowchart LR
  main["__main__"] --> app
  app --> cli & gui & tui
  tui --> cli & detect & prefixes
  cli --> activity & cleanup & desktop & detect & doctor & extract & hints & inno & memlimit & namelinks & portable & prefix_delete & prefixes & preflight & report & route & runner & safety & scan & setup_choices & setup_entries & summary & survey & timeline & unattended
  survey --> detect & extract & farc & farc_codecs & jsonout & media & route & safety
  gui --> activity & approval & assembly_art & build_progress & choices_panel & cleanup & detect & doctor & extract & fonts_local & i18n & installprefs & memlimit & namelinks & portable & prefix_delete & prefixes & preflight & report & route & runner & safety & scan & setup_choices & setup_entries & summary & theme & timeline & unattended & viewprefs & widgets
  approval --> theme
  summary --> timeline
  build_progress --> assembly_art & theme
  assembly_art --> theme
  viewprefs --> i18n & prefsfile
  installprefs --> viewprefs & prefsfile
  choices_panel --> setup_choices
  setup_choices --> detect & inno
  route --> setup_choices
  timeline --> setup_choices
  prefix_delete --> desktop & prefixes & procgroup & runner & timeline
  route --> changes & detect & extract & farc & inno & memlimit & namelinks & prefixes & runner & scan & setup_entries & timeline
  report --> desktop & doctor & farc & farc_codecs & hints & inno & namelinks & prefixes & route & runner
  hints --> detect & unattended
  setup_entries --> desktop & detect & inno & procgroup & route
  runner --> changes & memlimit & portable & prefixes & preflight & procgroup & progress & scan & timeline & unattended & windows
  namelinks --> detect & extract & inno
  extract --> activity & detect & farc & farc_codecs & prefixes
  activity --> detect & timeline
  farc_codecs --> farc & farc_rolz & xtool & codecsmod
  inno --> detect & extract & farc & prefixes
  detect --> farc & inno
  farc --> detect
  timeline --> detect
  windows --> detect
  progress --> detect & procgroup
  scan --> detect & procgroup
  unattended --> detect & prefixes
  doctor --> farc_codecs & memlimit & scan
  portable --> prefixes & safety
  prefixes --> procgroup
  widgets --> pixelfont & theme
  codecsmod["_codecs (optional, native module)"]
```

Notes:
- `detect` ↔ `inno` is a cycle by design: `detect.detect()` calls `inno.read_fd()` on the open file (top-level import), and `inno.py` imports `detect.clean` inside a function, so loading either module first works. `inno` also imports `extract`, `farc` and `prefixes` inside functions.
- `detect` ↔ `farc` is the same kind of cycle: `detect` imports `farc` at the top, and `farc.summarise()` imports `detect.clean` inside the function.
- `inno` imports `extract` to reuse its folder handling (`_Tree`, `_make_dest`, name checks) and the `ExtractPlan` checks.
- `inno._temporary_files()` lists the stored `{tmp}` and `dontcopy` files; `_carried_names()` keeps those the `[Code]` also names bare or with `{tmp}`. `beside_files()` skips them and `summarise()` explains them once.
- Setup's questions: `inno.choices()` reads them from the parsed setup (`Choices`: languages, setup types, components and tasks as `Item`s, postinstall entries, what is not seen) and `Choices.answer()` / `resolve()` turn answers into the `inno.Choice` that `Choice.decide()` (the condition evaluator) already uses. `setup_choices.pick()` asks them (`ask()`, `yes_no()`, `number()`), takes them from `--language`/`--type`/`--components`/`--tasks`, or takes the defaults, and returns a `Picked` that knows its mode (Inno's switches for `unattended.UnattendedPlan.choice_args`; the `choice` for `setup_entries.plan_setup_entries()` and `inno.plan_inno_extract()`; or information only). `NativeInstallPlan.choices`, `RunOptions.choices_line` and `timeline.choices_entry()` record it. `choices_panel.ChoicesPanel` is the window's card, over `setup_choices.window_rows()` / `window_choice()`.
- `route` and `setup_entries` import each other inside functions only (`route.run_native()` calls `setup_entries.apply_entries`; `setup_entries` uses `route.written_files`), so loading either module first works.
- `route` imports `runner` only for `logs_root()`; the Wine fallback is run by `cli.py` through `runner`. The native route starts no process except `wineboot` (and `clamscan` with `--scan`).
- `route` imports `namelinks` inside `choose_route()` only, for `--link-names`.
- Most imports in `cli`, `gui`, `route`, `runner` and `prefix_delete` are inside functions, so `gitfurl cli doctor` does not load `extract`. It does load `farc`, `farc_codecs` and `farc_rolz`: `doctor.native_decoders()` imports `farc_codecs` to report the native module (checked on 2026-11-30 by calling it and listing `sys.modules`).

## Entry points

| What | Where | Notes |
|---|---|---|
| `gitfurl` (console script) | `app.main()` | from `pyproject.toml` `[project.scripts]` |
| `python -m gitfurl` | `__main__.py` → `app.main()` | |
| Booklet window (default) | `app.open_booklet()` → `qt.window.run()` | Opens on Build; the app can fall back to classic if Qt cannot load or start |
| Classic window | `gui.main(start="library", prefix=None, driver=None)` | `driver` is the test hook `tests/gui_stop_driver.py`, `tests/gui_native_driver.py` and `tests/gui_delete_driver.py` use |
| `gitfurl tui FILE` | `tui.main()` → `tui.preview()` → `cli.main(["install", "--dry-run", …])` | terminal preview of the dry run for each existing prefix; needs `curses` and a terminal |
| `gitfurl cli doctor` | `doctor.run_doctor()`, `format_report()`, `dependency_previews()` | read-only probes with a timeout; APT previews are printed, never run |
| `gitfurl cli install` | `cli.main()` → `choose_route()` → `_native_install()` or `_real_install()` (the Wine route's dry run is printed in `main()`) | see the flow below and [pipeline.md](pipeline.md) |
| `gitfurl cli queue` | `cli._queue_command()` → `_plan_entry()`, one approval, then `batch.QueueRun.next()` → `_queue_run_entry()` | each start compares a fresh plan and file checks with the approved ones, then runs the retained plan. |
| `gitfurl cli extract` | `cli._extract_command()` → `extract.plan_extract()`, `extract.extract()` (through `route.run_native()` with a CRC opt-in or `--verify-md5-list`, for the log and timeline) | FreeArc archives beside the installer, into an existing prefix |
| `gitfurl cli extract-inno` | `cli._extract_inno_command()` → `inno.plan_inno_extract()`, `inno.extract_inno_files()` | files Inno Setup stores for `{app}` |
| `gitfurl cli prefix create` / `list` | `cli._prefix_command()` → `runner.runtime_env()`, `prefixes.create_prefix()`, `list_prefixes()` | Wine or Proton (`umu-run`) |
| `gitfurl cli prefix delete` | `cli._prefix_delete_command()` → `prefix_delete.plan_delete_prefix()`, `perform_delete_prefix()` | also the library's "Delete..." (`gui.delete_clicked`, on a thread) |
| `gitfurl cli desktop-entry` | `cli._desktop_command()` → `desktop.plan_desktop()`, `check()`, `apply()` | optional menu entry and icon in the user's data folder |
| `gitfurl cli log` | `cli._log_command()` → `timeline.latest()`, `kept()`, `read_text()` | read-only: a prefix's latest timeline, or the list |
| `gitfurl cli check` | `cli._check_command()` → `checkfiles.check()` (the record is written by `checkfiles.Recorder`, passed from `route.run_native()` to `extract.extract()`) | read-only: re-reads the files a native unpack wrote and compares size and CRC-32; the window's Library uses it through `qt/checkdialog.py` |
| `gitfurl cli survey` | `cli._survey_command()` → `survey.find()`, `survey.run()` → `survey.plan_one()` (→ `detect.detect()`, `route.choose_route()`) | read-only dry run of every installer in a folder; with `--images`, after approval, `media.AttachedDisc` per disc image; the window's Library uses it through `qt/surveydialog.py` |
| `gitfurl cli report` | `cli._report_command()` → `report.probe_wine()`, `report.build_report()`, `write_report()` | a scrubbed support report of a run, printed or written to a new file; also the window's "Copy support report" and "Save…" (`gui.support_report_view()`, `open_support_report`) |
| Native module build | `tools/build_codecs.sh` (maturin), or `nix build .#codecs` | puts `gitfurl/_codecs.abi3.so` into `src/` (ignored by git); see [development.md](development.md) |
| Native checksum tool (manual) | `native/gitfurl-codecs/examples/cmcheck.rs` | prints CRC-32s and SHA-256s, writes no decoded data |
| Install script (run by a user) | `install.sh` | downloads the release program and `SHA256SUMS` over HTTPS, checks it, installs it or runs it once; the only network-using file, never called by the app (see the [user guide](user-guide.md#install-script)) |
| Sandbox wrapper (manual) | `tools/sandbox.sh` | bubblewrap, network off, NixOS only; not part of the app |
| Artwork generator | `tools/make_manual_assets.py` (`tools/make_assets.py` runs the same `main()`) | banner, social preview, icon and Project Facts SVGs, drawn as booklet pages from the `theme.py` palette, and the app's house stages in `src/gitfurl/art/`; `--check`, `--png`, `--social-png` (see [design-system.md](design-system.md#artwork)) |
| FreeArc developer tools (manual) | `tools/check_farc_block.py`, `tools/bench_farc_synthetic.py`, `tools/fuzz_farc.py`, `tools/probe_farc_footer.py`, `tools/xtool_census.py` | one block against reference checksums, synthetic timings, bounded fuzz targets, a footer report, a counts-only census of a block's precomp stream (and, with `--rebuild-trial`, an in-memory rebuild of its lz4 pieces checked against the files' CRC-32s); see [development.md](development.md) and [testing.md](testing.md#bounded-freearc-fuzz-targets) |
| Container smoke test (manual) | `tools/container_smoke.py` | a synthetic installer in the container image; see [docker.md](docker.md) |
| Documentation screenshots (manual) | `tools/screenshots_qt.py` | drives the booklet window (`qt.window.BookletWindow`) in an empty demo home with a synthetic installer, offscreen or under Xvfb, and saves each picture with `QWidget.grab()`; writes the PNGs for the README and the user guide |
| Classic window screenshots (manual) | `tools/screenshots.py` | drives `gui.main(driver=...)` in an empty demo home under Xvfb with a synthetic installer |
| Release build | `.github/workflows/release.yml`, `packaging/gitfurl.spec`, `packaging/release-requirements.txt` | PyInstaller single file on a `v*` tag, draft release; hash-pinned Python tools; it builds the native module (Rust 1.99.1, maturin 1.15.0, `cargo test --locked`) and bundles it with the Qt window (PySide6 Essentials, xcb only) and the house pictures; the smoke test requires each of cm, rolz, tor, grzip and mpz on the `native decoders:` line, `--qt-selftest` offscreen and both windows under Xvfb |

## Control flow: `gitfurl cli install`

```mermaid
flowchart TD
  A["cli.main(argv)"] --> B["runner.validate_installer()"]
  B --> C["detect.detect(): headers, inno.read_fd(), farc.read_fd() for archives beside it"]
  C --> L["--link-names: namelinks.propose_for()"]
  L --> D{"route.choose_route()<br/>auto · native · wine<br/>(CRC opt-ins passed to plan_extract)"}
  D -->|native| N1["NativeInstallPlan.describe()<br/>(dry run stops here)"]
  N1 --> N2["route.native_stops(): prefix, wine, scope, space, memory"]
  N2 --> N3{"approval<br/>typed yes or --yes"}
  N3 -->|yes| N4["--scan: scan.run_scan()<br/>native_prefix_create(): wineboot, mscoree/mshtml and menu builder off, incomplete marker"]
  N4 --> N5["run_native() → extract.extract()<br/>farc_codecs pull pipeline, CRC-32, Stop"]
  N5 --> N6["listings: program candidates, redistributables (not run)<br/>log 0600, optional event log, timeline, optional cleanup"]
  N5 --> N7["--apply-setup-entries: setup_entries.apply_entries()<br/>system.reg and user.reg (no Wine server running), .desktop files,<br/>timeline rows (route._tl_entries)"]
  D -->|wine or proton| W0{"--dry-run?"}
  W0 -->|yes| W1["build_plan() and the plan lines:<br/>portable, links, unattended, scan, memory, detection,<br/>preflight (with route.setup_unpacked())"]
  W0 -->|no| W2["_real_install(): build_plan(), plan_staging(), plan_cleanup()"]
  W2 --> W3{"approval"}
  W3 -->|yes| W4["namelinks.run_staged() → runner.run_tracked()"]
  W4 --> W5["run_with_prefix(): scan gate (clamscan) → create_prefix() → before-snapshot"]
  W5 --> W6["execute(): argv = systemd-run scope? + bwrap? + wine/umu-run + installer + unattended switches<br/>own process group, log 0600, ProgressMonitor, StallDetector"]
  W6 --> W7["after-snapshot → changes.compare()<br/>unattended.read_report(), memory report, optional cleanup, staging removed"]
  D -->|unsupported| X["route: unsupported, with the reason;<br/>cli.main() then goes on with the Wine/Proton plan"] --> W0
```

Rules visible in the flow:
- A dry run never falls through to a real run; both routes print the plan and stop.
- Without a terminal and without `--yes`, real actions exit with status 2 and change nothing.
- The process group gitfurl starts is the only thing it stops (`RunControl`, `procgroup.SigintGuard`); Ctrl-C ends with status 130.

## Control flow: the window

### Booklet window (default)

```mermaid
sequenceDiagram
  participant U as User
  participant Q as qt/window.py
  participant W as Worker thread
  participant C as Shared core
  U->>Q: Choose installer and prefix on Build
  Q->>C: Read route, preflight and plan with planview.py
  U->>Q: Build it, review the plan and approve
  Q->>W: Start the approved run
  W->>C: Run Setup through runner or unpack through route
  W-->>Q: Progress and result via Qt signals
  U->>Q: Stop, then confirm
  Q->>C: Signal the control for this run
```

### Classic window

```mermaid
sequenceDiagram
  participant U as User
  participant G as gui.py (Tk main loop)
  participant T as worker thread
  participant R as runner.py
  U->>G: choose installer and prefix
  G->>G: window_route_text(): detect + choose_route (shows what the CLI would pick)
  G->>G: describe_plan(), plan_checklist(), preflight
  U->>G: Run (approval.ask(): the summary and the full plan)
  G->>T: run_in_thread(run_tracked(...))
  T->>R: run_tracked → run_with_prefix → execute
  R-->>G: progress lines and result via queue.Queue (polled by Tk's after())
  U->>G: Stop
  G->>R: RunControl.stop() (own process group, under a lock)
  R-->>G: TrackedResult: status, log path, ChangeReport
```

When the route is native, `run_clicked` hands over to `run_native_clicked`. It builds the plan with `native_plan_for` (the same stop checks as the command line, `route.native_stops`) and shows one approval. It then runs `route.perform_native` in a thread (scan, prefix creation, unpack), with `NativeControl` as Stop; the progress arrives as `gui.NativeSample`s, the Activity card reads an `activity.Activity` record once a second with `after()`, and the end text comes from `native_end_text`. The "Run Setup instead" switch and the Setup-only options choose the Wine/Proton flow above.

## Data flow: from the installer to files in the prefix (native route)

```mermaid
flowchart LR
  I["setup.exe"] -->|bounded reads| D["detect.Detection<br/>(Verdict, Evidence, Inno summary)"]
  A["*.bin / *.arc beside it"] -->|farc.read_fd: footer + directory, CRC-32| FA["farc.Archive<br/>(Entry, DataBlock, Method, warnings)"]
  FA --> EP["extract.ExtractPlan<br/>names checked, space, memory, CRC opt-ins"]
  D --> RC["route.RouteChoice<br/>(route, chosen_by, reasons, links)"]
  EP --> RC
  RC --> NP["route.NativeInstallPlan<br/>(+ setup_entries.SetupEntriesPlan)"]
  NP -->|approval| X["extract.extract()"]
  X -->|"farc_codecs.open_chain(): storing · lzma · exe · x86 · delta · rep · 4x4 · srep · rolz · cm · tor · grzip · bz3 · precomp · mpz"| F["files under drive_c/Games/PREFIX (or --dest)<br/>O_EXCL | O_NOFOLLOW, dir fds"]
  X --> L["log (0600), event log, timeline, ExtractResult"]
  NP -->|after a complete unpack| S["system.reg, user.reg, gitfurl-PREFIX-*.desktop"]
```

For `extract-inno` the source is the setup file itself: `inno.read_setup()` gives the header and entry lists, `plan_inno_extract()` chooses the `{app}` files, and `extract_inno_files()` streams each chunk (stored, zlib, bzip2, LZMA, LZMA2), undoes the x86 call filter and checks SHA-1 or SHA-256.

## The native module

`native/gitfurl-codecs` is a Rust crate (edition 2021) built with maturin into `gitfurl._codecs` (PyO3, stable ABI for Python 3.11 and newer). The Python bindings are behind the crate's `python` feature, so `cargo test` and `cargo clippy` need no Python.

| Path | What |
|---|---|
| `src/lib.rs` | the five decoders (`cm`, `rolz`, `tor`, `grzip`, `mpz`), `bz3`, `crc`, `lz4` and, with the `python` feature, `py.rs` |
| `src/lz4.rs` | LZ4 1.8.3's block compressors (`compress_hc`, `compress_fast`, `frame_bound`) over the vendored C library; the crate's only `unsafe` outside PyO3 (the FFI calls); tests in the same file |
| `src/bz3.rs` | the bz3 stage: bzip3's file format (header and chunk checks, `Decoder` with `begin`, `feed`, `finish`, `decode`, `memory_for`) over the vendored bzip3 library's block decoder (FFI calls, `unsafe`); the encoder is called only by its tests, which also write `tests/fixtures/bz3` (ignored test `write_fixtures`) |
| `build.rs`, `vendor/bzip3-1.5.5/` | bzip3 1.5.5's library (`libbz3.c` with libsais), unchanged (its `README.md` has the commit and SHA-256s), compiled with the `cc` crate |
| `build.rs`, `vendor/lz4-1.8.3/` | LZ4's `lib/` at v1.8.3, unchanged (its `README.md` has the commit and SHA-256s), compiled with the `cc` crate |
| `src/crc.rs` | CRC-32 (zlib's form) with any reflected polynomial, slice-by-8, tables cached per polynomial; tests in the same file |
| `src/py.rs` | the module: `cm_header`, `cm_decode`, `cm_decode_jobs`, `cm_job_count`, `rolz_block`, `rolz_decode`, `rolz_memory_for`, `tor_stream`, `tor_decode`, `grzip_header`, `grzip_block`, `grzip_decode`, `mpz_header`, `mpz_decode`, `Bz3Decoder`, `bz3_decode`, `bz3_memory_for`, `crc32_poly`, `lz4hc_compress`, `lz4_compress_fast`, `lz4f_frame_bound`, `lz4_compress_bound`, `CmError`, `RolzError`, `TorError`, `GrzipError`, `MpzError`, `Bz3Error`, `Lz4Error` |
| `src/tor/` | the tor stage (Tornado), from a clean-room specification: `mod.rs` (header, window, tables, pieces), `coders.rs` (byte, bit, Huffman and range coders); tests in `tests.rs` |
| `src/grzip/` | the grzip stage, from a clean-room specification: `mod.rs` (blocks), `ari.rs` (run coder with MTF or WFC), `transforms.rs` (inverse BWT and ST4, LZP, filters); tests in `tests.rs` |
| `src/mpz/` | the mpz stage (MP3 files), from a clean-room specification: `mod.rs` (container), `coder.rs` (range coder, cells, trees, SSE), `stream.rs` (items, reservoir, output queue), `frame.rs` (header, side info, scale factors, lengths), `spectral.rs` (values, regions, tables), `rebuild.rs` (bit canvas, CRC-16, main data), `tables.rs` and the generated `huff_data.rs` (ISO Huffman tables, from LAME; see THIRD_PARTY.md); tests in `tests.rs`, encoder for synthetic frames in `testkit.rs` |
| `examples/streamcheck.rs` | decodes raw tor, 4x4 and grzip streams and compares them with their originals (a vector checker; prints only ok or the reason) |
| `src/cm/` | the cm stage: `mod.rs`, `job.rs`, `input.rs`, `rans.rs`, `texture.rs`, `pixel.rs`; tests in `tests.rs`, `job_tests.rs`, encoder in `testkit.rs` |
| `src/rolz/` | the rolz stage, a port of `farc_rolz.py`: `mod.rs`, `container.rs`, `coder.rs`, `lz.rs`, `calls.rs`; tests in `tests.rs`, encoder in `testkit.rs` |
| `python/gitfurl/_codecs.pyi` | the type stub the wheel installs beside the module |
| `examples/cmcheck.rs` | the manual checksum tool |

`farc_codecs.py` uses `cm_header` and `cm_decode_jobs` (in `CmStage`) and `rolz_block` (in `RolzStage`, when `rolz_native()` is true). `cm_available()` is what `extract.plan_extract()` checks before it accepts a cm block. `xtool.lz4_rebuild()` uses `lz4hc_compress`, `lz4_compress_fast` and `lz4f_frame_bound` (the precomp stage's restore of lz4 pieces: `farc_codecs.PrecompStage` and `tools/xtool_census.py --rebuild-trial`); `xtool.lz4_available()` is what `farc_codecs.native_missing()` checks for a precomp block.

## Where files go

| Data | Location | Written by |
|---|---|---|
| Prefixes | `prefixes.prefixes_root()` (the games folder: `gamesfolder.current()`, by default `prefixes.default_prefixes_root()`, `$XDG_DATA_HOME/gitfurl/prefixes`) / NAME | `prefixes.create_prefix()`, `route.native_prefix_create()` |
| Games folder setting | `games_folder` in `$XDG_CONFIG_HOME/gitfurl/install-defaults.json` (0600) | `gamesfolder.save()` (Settings > Save, `gitfurl cli settings games-folder`) |
| Logs and event logs (mode 0600) | `runner.logs_root()` (`$XDG_STATE_HOME/gitfurl/logs`) | `runner.execute()`, `route.run_native()` |
| Timelines `<prefix>-<stamp>.timeline.txt` (mode 0600) | `runner.logs_root()`, beside the run's log | `timeline.Timeline.attach()` (from `execute()`, `run_native()`), or `Timeline.save()` when the run made no log |
| Staging folders of links (mode 0700, removed after the run) | `namelinks.staging_root()` / PREFIX-DATE-TIME-PID | `namelinks.Staging.create()`, `remove()` (`--link-names` on the Setup route) |
| Extracted files | `drive_c/Games/NAME` in the prefix (FreeArc: or the folder `--dest` names) | `extract.extract()`, `inno.extract_inno_files()` |
| Setup's registry values (opt-in) | `system.reg`, `user.reg` in the prefix; copies from before the change in `runner.logs_root()` (0600) | `setup_entries.apply_entries()` |
| Setup's menu entries (opt-in, outside the prefix) | `$XDG_DATA_HOME/applications/gitfurl-NAME-*.desktop` (0644) | `setup_entries.apply_entries()` |
| The window's menu entry and icon (opt-in) | `$XDG_DATA_HOME/applications/gitfurl.desktop`, `$XDG_DATA_HOME/icons/hicolor/64x64/apps/gitfurl.png` | `desktop.apply()` |
| The window's view settings and the language | `$XDG_CONFIG_HOME/gitfurl/view.json` (usually `~/.config`; 0600) | `viewprefs.py` |
| Saved installation defaults (the scan switch saves its choice immediately) | `$XDG_CONFIG_HOME/gitfurl/install-defaults.json` (0600) | `installprefs.save()` |
| Prefix deletion log `<prefix>-<stamp>.delete.log` and timeline (mode 0600) | `runner.logs_root()` | `prefix_delete.perform_delete_prefix()` (it also removes the prefix and the menu entries gitfurl wrote for it) |
| Inno Setup's own log (unattended) | inside the prefix, with a bounded `.setup.log` copy beside the run log | Setup writes the original; `unattended.read_report()` reads it and the runner keeps the bounded copy |
| A support report (only when asked, mode 0600, a new file, never through a link) | the file the user names (`report -o FILE`, the window's Save…) | `report.write_report()` |
| Nothing else | - | the read-only layer writes nothing |

## Build and test map

```mermaid
flowchart LR
  subgraph ci["ci.yml (push to main and PRs)"]
    subgraph test["test job (Python 3.11 and 3.12)"]
      c1["tracked-file check: no installers, archives, keys, files over 1 MiB"]
      c2["shellcheck: tools/sandbox.sh, tools/build_codecs.sh, docker/entrypoint.sh, .githooks/pre-commit"]
      c3["ruff==0.11.13 check ."]
      c4["PYTHONPATH=src pytest==9.0.3 -q (xvfb for the window tests)"]
    end
    subgraph nat["native job (Python 3.11, Rust 1.99.1)"]
      n1["cargo fmt --check, clippy (with and without the python feature), cargo test"]
      n2["tools/build_codecs.sh (maturin==1.15.0)"]
      n3["cm_available() check, then pytest with gitfurl._codecs"]
    end
    subgraph qtj["qt job (Python 3.11 and 3.12, ubuntu-24.04)"]
      q1["PySide6_Essentials==6.12.0 import check (offscreen platform)"]
      q2["PYTHONPATH=src pytest tests/test_qt_*.py offscreen; fails on any skip"]
    end
    c5["secrets job: gitleaks over the whole history"]
    c6["artwork job: make_manual_assets.py --check, two --social-png renders with pinned resvg 0.50.0, compared with the tracked PNG"]
  end
  codeql["codeql.yml: push, PR, weekly schedule"]
  rel["release.yml: v* tag → lint, test, native module, PyInstaller, smoke test, SHA256SUMS, draft release"]
  notify["release-notify.yml: published release → Discord"]
  hook[".githooks/pre-commit: same file rules locally"]
```

| Test file | Covers | Test-only helpers |
|---|---|---|
| `tests/test_gitfurl.py` | `app`, `cli`, `doctor`, `detect`, `prefixes`, `runner`, `preflight`, `procgroup`, `progress`, `changes`, `cleanup`, `gui` plain functions, `route` | `tests/farc_writer.py` |
| `tests/test_cli_json.py`, `tests/test_cli_completions.py` | JSON schemas and refusal paths; shell completion output | - |
| `tests/test_media.py`, `tests/test_discdelete.py`, `tests/test_survey.py` | Disc image lifecycle and deletion guards; folder survey planning, limits, image handling and report output (survey on main, not yet released) | - |
| `tests/test_checkfiles.py`, `tests/test_prefixrecord.py`, `tests/test_runhistory.py` | Checks against native file records, prefix identity and run history | - |
| `tests/test_gamesfolder.py`, `tests/test_network_mount.py`, `tests/test_no_host_clamscan.py`, `tests/test_prefsfile.py` | Games folder and mount checks, scan isolation and preferences | - |
| `tests/test_hints.py`, `tests/test_native_language.py`, `tests/test_native_offer.py`, `tests/test_plan_sections.py`, `tests/test_setup_sound.py`, `tests/test_setupprompt_report.py`, `tests/test_style_contrast.py` | Setup failure hints, native language selection and route advice, plan sections, Setup sound and messages, window colour contrast | - |
| `tests/test_qt_*.py` | Booklet offscreen suite: window selection and fallback, layout and clipping, focus and accessible names, Build and route choices, Library and survey, Settings, run view and history, help, support and notifications. The real classic fallback check uses Xvfb | `tests/conftest.py`, `tests/test_qt_window.py` |
| `tests/test_queue.py` | `batch` (checks, differences, `QueueRun`), `cli queue`: planning, prefix collisions, dry run, JSON, a changed installer or prefix before an entry, stop on failure, keep going, Ctrl-C, Setup entries through a fake `run_tracked` | `tests/test_route.py` (`Base`, archive builders) |
| `tests/test_route.py` | `route` (choice, native plan and run, `setup_unpacked`), `cli install` on both routes, `extract.unpacked_size` and the Setup route's preflight, `gui.window_route_text` | `tests/farc_writer.py`, `tests/inno_writer.py` |
| `tests/test_farc.py` | `farc` index reader, `detect` with archives | `tests/farc_writer.py` |
| `tests/test_method_status.py` | `farc.METHOD_STATUS` (the one table of methods gitfurl does not decode, with their status), the refusal's words, `RouteChoice.refused_methods()`, `cli install --dry-run` and its `--json` `methods` | `tests/farc_writer.py` |
| `tests/test_route_card.py` | `planview.route_card()`: native possible and chosen, possible but not chosen (the offer), refused with named, planned, needs-setup and unknown methods, a bad index CRC, the native module missing, Setup chosen by you | `tests/farc_writer.py` |
| `tests/test_qt_route_card.py` | the booklet window's route card (`qt/routecard.py`) offscreen: both columns, the chosen mark, the methods table and its scroll box, stacking when narrow, **Unpack natively instead** only when it applies | `tests/farc_writer.py` |
| `tests/test_farc_bad_crc.py` | `--accept-bad-index-crc`: `farc` warnings, `extract`, `route`, `timeline` rows, `cli extract` and `install`, `gui.window_route` | `tests/farc_writer.py` |
| `tests/test_farc_crc_variant.py` | archives sealed with a non-standard CRC-32 (`farc.CRC_VARIANTS`): the CRC helpers, detection, an extraction, a damaged file, mixed indexes, the refusal without the module | `tests/farc_writer.py` |
| `tests/test_farc_keep_bad_crc.py` | `--keep-bad-file-crc`: `extract` (kept files, details, every file failed), `route`, `timeline`, `cli extract` and `install` (cleanup skipped), `gui.crc_switches_reset` | `tests/farc_writer.py` |
| `tests/test_extract.py` | `extract`, `cli extract` | `tests/farc_writer.py` |
| `tests/test_destination.py` | `extract.parse_destination`, `ExtractPlan.dest_problem`, `_make_dest` with nested and linked parents, `cli extract --dest`, `cli install --dest` (unpack, listings, log, timeline, cleanup, Wine route), `{app}` in `setup_entries`, the window's destination functions with a mocked folder dialog | `tests/test_extract.py` (`Base`), `tests/test_setup_entries.py` (`EntriesBase`) |
| `tests/test_codecs.py` | `farc_codecs` (lzma, exe, delta, rep, 4x4, srep, VHASH, SipHash, AES), chains through `extract` | `tests/farc_writer.py` |
| `tests/test_farc_rolz.py` | `farc_rolz` (tables, bit reader, container, tokens and special blocks, the x86 call stage, records, damage, caps) and the rolz stage in `farc_codecs` (method strings, plan, chains from a file, Stop, an extraction) | `tests/rolz_writer.py`, `tests/farc_writer.py` |
| `tests/test_farc_x86.py` | `farc_codecs` x86 stage (blocks, framing, damage, caps, memory), its method strings, chains and an extraction; the specification's vectors when `GITFURL_X86_VECTORS` is set | `tests/farc_writer.py` |
| `tests/test_farc_cm.py` | `farc_codecs` cm stage (method string, chain position, memory, refusal without the native module; with it: jobs, threads, limits, Stop, damage, an extraction); the real vectors when `GITFURL_CM_VECTORS` is set | `tests/cm_writer.py`, `tests/farc_writer.py` |
| `tests/test_farc_tor_grzip.py` | the tor, 4x4-with-tor and grzip stages: method strings and classification, plan, refusal without the module, every fixture through its stage (also 777-byte chunks and output limits), 4x4 piece checks, Stop, 3,000 damaged or cut fixtures, an extraction; every vector when `GITFURL_TOR_GRZIP_VECTORS` is set | `tests/fixtures/tor_grzip/`, `tests/farc_writer.py` |
| `tests/test_farc_mpz.py`, `tests/mpz_writer.py` | `farc_codecs` mpz stage (method string, first-method rule, plan memory and note, refusal without the native module; with it: stored and literal-only streams from the test writer, damaged streams, chunks, the size cap, a chain with lzma, a full extraction with one block per file) |
| `tests/test_farc_bz3.py` | the bz3 stage: method strings, the plan and memory cap (also against the module's own count), plan and route texts, refusal without the module, every fixture through the stage (also 777-byte chunks), FreeArc's flag byte, output limits, a block larger than the files, Stop, refusals, the frame format, 1,000 damaged or cut fixtures, the writer's stored small-block streams alone and after srep, exe and delta, an extraction | `tests/fixtures/bz3/`, `tests/farc_writer.py` |
| `tests/test_farc_precomp.py` | `farc_codecs` precomp stage (method string, first-method rule, plan rows and memory line, srep's larger cap before it, refusal without the native module; with it: pieces, gaps, duplicates, threads, a small window, Stop, every refusal, damage, a precomp+lzma extraction with CRC-32 checks) | `tests/xtool_writer.py` (`lz4_record`), `tests/farc_writer.py` |
| `tests/test_md5_verify.py` | `inno.read_md5_list` (one stored file decoded in memory in every layout, the call filter, its checksum, which entries count, the list's text forms) and `--verify-md5-list` in `extract` (plan line, match by path, the CRC policy for a mismatch, counts, result and timeline lines, refusals) | `tests/inno_writer.py`, `tests/farc_writer.py` |
| `tests/test_xtool.py` | `xtool`, the read-only precomp stream reader (phase 1 of `docs/xtool-design.md`): the header in each layout, records, plain data, duplicates, lz4 option words in both bit orders, the census (by kind and by codec group), refused, cut and damaged streams; `tools/xtool_census.py`'s layout tee and its counts-only JSON | `tests/xtool_writer.py` |
| `tests/test_lz4.py` | LZ4 1.8.3 in the native module: round trips through a small block decoder in the test, 40 determinism vectors (checked against two separate builds of the v1.8.3 tag), capacity refusals; `xtool.lz4_rebuild` by option word; `tools/xtool_census.py --rebuild-trial` (CRC-32 and MD5-list counts) on a synthetic stream | `tests/xtool_writer.py` |
| `tests/test_farc_rolz_native.py` | the rolz stage's native decoder against `farc_rolz` (every block, record and container `tests/test_farc_rolz.py` builds, its token streams, refused tokens and x86 call cases as records: the same bytes and pieces, or the same refusal text), the choice between them in `RolzStage`, errors from `read` and Stop; the real block when `GITFURL_ROLZ_VECTORS` is set | `tests/test_farc_rolz.py`, `tests/rolz_writer.py` |
| `native/gitfurl-codecs` (`cargo test`) | the cm-stage decoder in Rust: header, models, every match kind and special mode it decodes, refusals, damage, threads; the rolz decoder: the rANS reader (random round trips, several packets, damage), tables, container, records, refusals, random damage without a panic | `src/cm/testkit.rs` (test encoder), `src/rolz/testkit.rs` (rANS encoder, literal records) |
| `tests/test_inno.py` | `inno` reader, `[Code]` scan, preflight, `extract-inno`, `detect` and `cli` lines | `tests/inno_writer.py` |
| `tests/test_unattended.py` | `unattended`, its CLI and window options | - |
| `tests/test_setupprompt.py` | `setupprompt` (log parser, safe log read, fake `xdotool`, watcher), its runner wiring, `doctor`'s xdotool line, `progress` keeping a closed file's last position | - |
| `tests/test_wine_settings.py` | `procgroup.wait_for_server` (a fake `wineserver` recording its arguments, `WINEPREFIX` and own process group; the timeout leaving it running; failures; portable, Proton and no wineserver start nothing), its place in `runner.execute` (after Setup, before the changes report's registry read; log, timeline, event) and after `wineboot` in `prefixes.create_prefix` | - |
| `tests/test_setupprompt_cli.py` | the command line with Setup's message boxes: a terminal (pty), `--setup-answer`, no terminal (fake `wine` and `xdotool`) | `tests/test_setupprompt.py` |
| `tests/test_gui_prompt_xvfb.py` | the window's "Setup asks" dialog under Xvfb | `tests/gui_prompt_driver.py`, `tests/gui_stop_driver.py` |
| `tests/test_wine_dest.py` | the install folder on the Setup route: `/DIR=` for `--unattended` and the wizard (one argument), the native route's refusals, `DEST_NOT_INNO`, an existing chosen folder, the plan text, the folder after the run, the support report, `gui.describe_plan`, and the Install folder row in the real window | `tests/test_setup_choices.py` (`Base`), `tests/gui_folder_driver.py` (`xvfb-run -a`) |
| `tests/test_setup_choices.py` | `inno.choices()` (defaults from types and flags, exclusive groups, names checked, the record line, Inno's switches, what is not seen), `setup_choices` (y/n and numbered questions asked again, the wizard order, end of input, `pick`), `cli install` (dry run, `--yes`, no terminal, a mocked terminal, the answer options), `extract-inno` and `setup_entries` filtered by the answers, the FreeArc and `[Run]` notes, the native log, the window's rows and choice, and the card in the real window | `tests/inno_writer.py` (components and tasks with descriptions, group headings and conditions), `tests/farc_writer.py`, `tests/gui_choices_driver.py` (`xvfb-run -a`) |
| `tests/test_portable.py` | `portable`, `runner` wrapping, window option | - |
| `tests/test_portable_mode.py` | `paths` (portable mode: the variable, the folder beside the program, refused links and other users' folders, the faked mount table for FAT, exFAT and NTFS), the moved locations, `protected_roots`, cleanup, disc image and prefix delete guards, menu entries, plan, doctor, window and support report lines | - |
| `tests/test_scan.py` | `scan`, the scan gate, the database version (with the `clamconf` fallback), `doctor` lines | - |
| `tests/test_memlimit.py` | `memlimit`, `runner` scope, `doctor`, window option | `tests/test_gui_polish.py` (`run_window`) |
| `tests/test_progress.py` | `progress` (monitor stop), the memory limit's adjuster stop | - |
| `tests/test_activity.py` | `activity` (the live record through chains, srep, cm jobs, wording, rates and estimate, the command line and window text), the stages' counters in `farc_codecs`, `progress.process_info`, `tree_scan` and `procgroup.group_members` (fake `/proc`, a real child), the counters' cost | `tests/farc_writer.py`, `tests/cm_writer.py` |
| `tests/test_crash.py` | `progress.prefix_processes` (crash handler), `windows` (fake `xwininfo`/`xprop`: order, size and map-state filters, the newest and top window), the crash and stall notes in `runner` | `tests/test_gitfurl.py` (`RunEventHelpers`) |
| `tests/test_approval.py` | `approval`: the summary lines for both routes, one-sentence option notes, and (under `xvfb-run -a`) the dialog holds the full plan unchanged and Cancel answers no | - |
| `tests/test_summary.py` | `summary`: native and Wine results, checksum warnings, a non-zero exit, Wine allocation messages, a stop, nothing written; `gui.open_folder` starts only `xdg-open` on a real folder | - |
| `tests/test_gui_polish.py` | `theme`, `widgets`, window polish (window parts skipped without `xvfb-run` or tkinter) | - |
| `tests/test_timeline.py` | `timeline` (format, folding, caps, cleaning, the file), rows from a mocked Wine run and a native unpack, `cli log` and `install --timeline` | `tests/test_gitfurl.py` (`RunEventHelpers`), `tests/test_native_run.py` (`NativeBase`), `tests/test_route.py` |
| `tests/test_report.py` | `report` (the three passes, stable placeholders, rounded and exact sizes, the check that refuses a name left in, `-o` mode 0600 without overwrite or links), `cli report`, `gui.support_report_view`; the logs a mocked Wine run and a native unpack really write | `tests/test_gitfurl.py` (`RunEventHelpers`), `tests/test_native_run.py` (`NativeBase`), `tests/inno_writer.py`, `tests/farc_writer.py` |
| `tests/test_view.py` | `viewprefs`, the result headline and done row, the Help texts (no window) | - |
| `tests/test_gui_stop.py` | Stop in the real window | `tests/gui_stop_driver.py` (`xvfb-run -a`) |
| `tests/test_namelinks.py` | `namelinks` (mapping, staging folder and its removal), the route with links, `cli install --link-names`, the window's plain functions | `tests/inno_writer.py`, `tests/farc_writer.py` |
| `tests/test_setup_entries.py` | `setup_entries` (constants, Wine's registry format and edits, plan, apply, menu entries), `procgroup.prefix_server_running`, `route.run_native` with the entries and their timeline rows, `cli install --apply-setup-entries` (also with `--timeline`) | `tests/test_route.py` (`Base`), `tests/inno_writer.py` (`WReg`, `WIcon`) |
| `tests/test_native_run.py` | `route.native_stops`, `route.perform_native` (stop checks, Stop during the scan and wineboot, cancel) | `tests/test_route.py` (`Base`, archive builders on `tests/farc_writer.py`) |
| `tests/test_gui_native.py` | the window's native-route plain functions (route switches, stop texts, footer, root refusal, plan and approval, progress, end text, cleanup) | `tests/test_native_run.py` (`NativeBase`) |
| `tests/test_gui_native_xvfb.py` | the native route in the real window: Run and the unpack, Stop, the "Run Setup instead" switch, the setup entries switch in the plan and the approval, declining the approval, the Install folder row (Browse with a stand-in folder dialog, a refusal, a nested unpack, the reset); the Timeline card (the plan's rows before the run, the route reason, Stop and the done line), its "Copy support report" dialog (Copy, Save…) and the library's Last run | `tests/gui_native_driver.py` (`xvfb-run -a`) |
| `tests/test_wineboot.py` | `prefixes.wineboot_env`, `with_wineboot_env`, `wineboot_line`; `--wine-addons` on `install` and `prefix create`; the window's plan line | - |
| `tests/test_wine_menus.py` | `prefixes.merge_dll_overrides`, `without_wine_menus`, `MENU_LINE`; the menu-builder override in `runner.build_plan` (Wine, Proton, portable), `prefixes.plan_create`, `runner.execute`, `prefix create` and `install --create-prefix` (Wine and Proton) and the dry run | - |
| `tests/test_gui_stall.py` | which crash and stall notes the window keeps on screen; the 120 s stall advice | - |
| `tests/test_desktop.py` | `desktop`, `cli desktop-entry` | - |
| `tests/test_install_script.py` | `install.sh` with `sh` (fake program served from a local folder, fake curl and wget, `id` and `uname` shims) | - |
| `tests/test_prefix_delete.py` | `prefix_delete` (refusals, `in_use`, counts, deletion with links, swaps, mounts, menu-entry matching, log and timeline), `cli prefix delete`, the window's plan and result texts | `setup_entries.shortcut_text` for the entries |
| `tests/test_gui_delete_xvfb.py` | the library's "Delete..." in the real window (Cancel and OK) | `tests/gui_delete_driver.py` (`xvfb-run -a`) |
| `tests/test_choices_focus.py` | `choices_panel`: keyboard focus kept on the same choice when the card is rebuilt, and not moved to a disabled control | - |
| `tests/test_native_plan_advice.py` | `route`, `namelinks`, `detect`, `timeline`: the native plan's advice (a `--link-names` suggestion without turning it on, mapped and missing names, no Setup-only warnings on the native route, the setup-entries wording) | `tests/test_namelinks.py` (`Base`) |
| `tests/test_wine_allocations.py` | `runner`, `timeline`: Wine's allocation errors counted in the last 2 MiB of Setup's output | `tests/test_gitfurl.py` (`RunEventHelpers`) |
| `tests/test_farc_block_check.py` | `tools/check_farc_block.py` with synthetic blocks (lzma, rolz with each backend, cm; wrong reference, memory cap, bounds and links, no paths or hashes in the output) | `tests/rolz_writer.py`, `tests/cm_writer.py` |
| `tests/test_farc_fuzz_harness.py` | `tools/fuzz_farc.py` smoke mode for every target, reproducibility, a seed folder that already exists | - |
| `tests/test_native_place.py` | `route.NativePlace` from a synthetic two-archive installer (`on_place`, the event log's progress events, `perform_native`), `planview.native_place_text`/`method_words`, the `--progress` lines with the archive count | `tests/test_route.py` (`Base`) |
| `tests/test_installprefs.py` | `installprefs` (round trip, reset, only the allowed booleans, a link neither read nor replaced) | - |
| `tests/test_onboarding.py` | `i18n` catalogs and placeholders, the language in `viewprefs`, an old `view.json` with `tutorial_seen` and `guided` still loads and those keys are not written back | - |
| `tests/test_assembly_art.py` | `assembly_art`: the model's bounds, support and overlaps, deterministic SVG, the painter's order, the palette | - |
| `tests/test_build_progress.py` | `build_progress`: the last piece kept for a finished run; unknown progress adds no pieces | - |
| `tests/test_manual_assets.py` | `tools/make_manual_assets.py`: the tracked SVGs reproduce, are static and use only palette colours, README images exist, the social preview stays 1280×640, the steps are numbered, the icon tiles cover the g, Project Facts keeps its safety text and four steps, the social export accepts only resvg 0.50.0 and refuses renderer messages | - |
| `tests/test_fonts_local.py` | `fonts_local`: the bundled fonts and their licences exist, only those paths are registered, fallbacks without Fontconfig or files | - |
| `tests/test_workshop_theme.py` | `theme`: contrast of the primary and selected colours, status colours separate from the primary, the font preferences | - |

Test-only helpers (not tests themselves):

| Helper | What it builds or drives |
|---|---|
| `tests/farc_writer.py` | FreeArc archives in memory, and test encoders for exe, x86, delta, rep, 4x4 and srep (`ENCODERS`) |
| `tests/inno_writer.py` | Inno Setup setup.exe files in memory (`WFile`, `WRun`, `WIcon`, `WReg`, `Spec`) |
| `tests/rolz_writer.py` | rolz data for the rolz tests |
| `tests/cm_writer.py` | cm-stage streams of stored segments, for the stage's wiring tests |
| `tests/gui_stop_driver.py` | the real Stop handler inside `gui.main()`; its `button`, `pump`, `settle` and `label_texts` helpers are shared by the other drivers |
| `tests/gui_native_driver.py` | the window's native route inside `gui.main()` |
| `tests/gui_delete_driver.py` | the library's "Delete..." inside `gui.main()` |

Local checks on Python 3.11 with the CI pins (see [development.md](development.md)):

    python -m pip install 'ruff==0.11.13' 'pytest==9.0.3'
    ruff check src tests
    PYTHONPATH=src python -m pytest -q tests

Manual runs with real or synthetic installers go through `tools/sandbox.sh` only; they are recorded in [testing.md](testing.md).

## What this map does not show

- The internal structure of `gui.py` (pages, dialogs and the run loop in one `main()` closure).
- `tui.py` has no tests of its own; its pseudo-terminal check on 2026-11-28 is in [testing.md](testing.md#roadmap-previews-2026-11-28-utc). Its pages are named in the [user guide](user-guide.md); the map shows only its calls into the core.
- Decoder internals of `farc_codecs.py`, `farc_rolz.py` and the native crate, and the record layouts of `inno.py`: they follow the clean-room specifications, which are not in the repository.
- Timing: which calls happen on Tk's thread and which on the worker thread beyond the sequence above.

## FreeArc index CRC opt-in

`cli.py` and the window's Options pass `accept_bad_index_crc` through `choose_route()` to `plan_extract()` and `farc.read_archive()`. The plan keeps the choice for `extract()`'s `read_fd()` recheck. The reader records failed CRC values in `Archive.warnings`; `ExtractPlan.describe()`, `route.run_native()` and `timeline.archive_warning_entries()` show them in the plan, approval, log and timeline. File CRC checks remain in the extraction writer. `detect.detect()` does not take the option, so its evidence lines still say that the index could not be read. `tests/test_farc_bad_crc.py` covers this path with synthetic archives.

`keep_bad_file_crc` (`--keep-bad-file-crc`, the window's "Keep files whose CRC-32 does not match" switch) takes the same path into `ExtractPlan`. `extract._write_all()` then keeps a file whose CRC-32 does not match instead of unlinking it; `ExtractResult` records `crc_kept`, `crc_details` (name, stored, computed, outcome; written in full to the log by `route.run_native()`) and `all_failed` (archives whose every file failed). `ExtractResult.lines()`, `route._tl_unpack_end()` and `timeline.archive_warning_entries()` give the warning, the counts and, with the option off, the suggestion. `gui.WINDOW_WORDS` turns both flags into the switches' names, and `gui.crc_switches_reset()` puts both switches back to off when another installer is chosen. `tests/test_farc_keep_bad_crc.py` covers it.

## The destination (native route)

`--dest` (`cli install`, `cli extract`) and the window's Install folder row give a Windows path. `extract.parse_destination()` checks it without reading anything (drive C:, below `C:\`, Windows names, Wine's own folders) and raises `DestinationRefused`, a `ValueError` that is not an `ExtractRefused`, so a bad path stops the command instead of choosing the Wine/Proton route. `plan_extract(dest=...)` and `choose_route(dest=...)` pass it on; `ExtractPlan.with_destination()` sets `dest_parts`, `dest` (`drive_c/<parts>`) and `dest_chosen` without reading the archives again (the window applies it to its cached route choice). `ExtractPlan.target` is the Windows path, and every user of the destination reads `target` or `dest`: `route.listings()` (start lines), `setup_entries.plan_setup_entries()` (`{app}`), `route.run_native()` (log, timeline), the cleanup's protected folders. `ExtractPlan.dest_problem()` (called by `problem()`) checks the prefix as it is now with `lstat` and bounded folder listings (`extract.destination_problem()`, shared with the Setup route); `extract._make_dest()` walks the parts from `drive_c` through fds (`O_NOFOLLOW`), creating missing parents with mode 0755, except a Program Files folder. The window's plain functions are `gui.destination_from_pick()`, `gui.pick_destination()` (the folder dialog is passed in), `gui.destination_last_part()` and `gui.destination_browse_state()`.

On the Setup route the same `--dest` (or the row) becomes Inno Setup's `/DIR=`. `unattended.setup_folder_plans()` is the one toolkit-free place that turns `--unattended`, the folder and Setup's choices into an `UnattendedPlan` (its `target` and `dest_chosen`) or a `WizardFolder` (only for a chosen folder: the wizard's suggested folder); the command line calls it directly and the window through `gui.setup_plans_for()` (with `unattended.dest_from_window()`: an empty row or `C:\Games\PREFIX` means the route's default). `plan_wizard_folder()` refuses an installer that is not Inno Setup (`DEST_NOT_INNO`); `setup_folder_problem()` refuses a chosen folder that exists already (Inno's `/DIR=` would merge into it). `runner.build_plan(wizard_folder=...)` puts `/DIR=` in argv as one argument; after the run `WizardFolder.after_run()` or `UnattendedReport` says whether the folder exists, `report._collect_from_log()` learns the folder's names from `/DIR=` so the support report scrubs them, and `setup_choices.Picked.folder` shows "your answer" in the plan's choices.
