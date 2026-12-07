<p align="center">
  <img src="assets/banner.svg" alt="gitfurl: Windows installers on Linux, made child’s play. A house built in three steps: foundation, walls, then roof and open door" width="720">
</p>

<h1 align="center">gitfurl</h1>

<p align="center">Windows installers on Linux, made child’s play<br><sub>Your installer. Your plan. Snap it together.</sub></p>

<p align="center"><b>Run a Windows installer you already have on Linux, in its own Wine environment, with a plan you approve first.</b></p>

<p align="center">
  <a href="https://github.com/undecuple/gitfurl/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/undecuple/gitfurl/ci.yml?branch=main&label=CI&labelColor=222B29&style=flat-square" alt="CI status"></a>
  <a href="https://github.com/undecuple/gitfurl/releases/latest"><img src="https://img.shields.io/github/v/release/undecuple/gitfurl?label=release&color=F65A1D&labelColor=222B29&style=flat-square" alt="Latest release"></a>
  <a href="LICENSE"><img src="docs/assets/badges/licence.svg" alt="Licence: GPL-3.0-or-later"></a>
  <img src="docs/assets/badges/platform.svg" alt="Platform: Linux">
  <img src="docs/assets/badges/python.svg" alt="Python 3.11 or newer">
  <img src="docs/assets/badges/runtime.svg" alt="Runtime: Wine, or optional Proton">
</p>

<p align="center"><a href="#getting-started">Getting started</a> · <a href="docs/user-guide.md">User guide</a> · <a href="docs/status.md">Status and known issues</a> · <a href="#ai-use">AI use</a> · <a href="#community">Community</a> · <a href="https://github.com/undecuple/gitfurl/issues/new/choose">Report a bug</a></p>

<p align="center"><img src="docs/assets/divider-blocks.svg" width="660" alt=""></p>

Gitfurl is a Linux app with a window and a command line. You give it a Windows installer you already have. It shows you a plan, and nothing runs until you approve it. Each installer goes into its own Wine folder (a "prefix"), so your other Wine programs are not touched.

- **It picks a route and says why.** For some installers, gitfurl can unpack the game's archives itself, without running Setup (the "native route"). Otherwise it runs Setup with Wine, or with Proton through umu-run if you choose that.
- **You can watch the run.** A live Activity card and a timeline show what is happening. The timeline stays available afterwards.
- **Extra steps are optional.** The CLI scan is opt-in (`--scan`). With no saved scan choice, either window turns the scan on if its startup check finds a fresh ClamAV database. You can also choose another target folder and enable other options. The [user guide](docs/user-guide.md) explains each one.
- **You can ask for help safely.** "Copy support report" (or `gitfurl cli report PREFIX`) makes a report with your names and paths removed. You read it before you share it.

<p align="center">
  <a href="docs/project-facts.svg">
    <img src="docs/project-facts.svg" alt="Project facts: four steps (choose an installer, prepare a space, review and approve, follow the build) shown as a house being built, and the limits" width="660">
  </a>
</p>

> **Current release: [v1.8.1](https://github.com/undecuple/gitfurl/releases/tag/v1.8.1).** The Linux x86-64 program includes the booklet (Qt) window and the native cm, rolz, tor, grzip, mpz and bz3 decoders. It also includes the precomp stage for supported LZ4 pieces. The release build checked that doctor reports the six decoders, that the offscreen booklet self-check passes, and that both windows stay open for 6 seconds on a virtual display. The booklet window needs the system's OpenGL library (`libGL.so.1`); without it, `cli doctor` reports PySide6 as unavailable (seen with the published v1.7.0 program on NixOS, 2026-12-02; since v1.8.0 doctor also names the missing library). Whether any particular installer works is not known. See [tested setups and known issues](docs/status.md).

![The booklet window's Build page with a synthetic installer chosen: step 1 lists the parts (setup.exe, one archive, the prefix "default") beside the house outline, step 2 says gitfurl unpacks the files itself and shows Setup's tasks, step 3 has the Build it button](docs/screenshot.png)

*The booklet window's Build page on 2026-12-01, from the code after 1.6.0, on a virtual display in a demo home folder (`/home/demo`). The installer is a synthetic Inno Setup file with one small archive of made-up data, built by the test helpers; nothing was run. The screenshot script chose the existing demo prefix "default" and set the tool checks (Wine found, umu-run missing). More pictures are in the [user guide](docs/user-guide.md).*

<p align="center"><img src="docs/assets/divider-parts.svg" width="660" alt=""></p>

## Getting started

### Get it

Download all four files from the [v1.8.1 release](https://github.com/undecuple/gitfurl/releases/tag/v1.8.1) into one folder: the Linux x86-64 program, `SHA256SUMS`, `THIRD_PARTY.md`, and `BUNDLED.txt`. In that folder:

    sha256sum -c SHA256SUMS &&
      chmod +x gitfurl-v1.8.1-linux-x86_64 &&
      ./gitfurl-v1.8.1-linux-x86_64 cli doctor

Go on only if the check reports all three files as OK. `SHA256SUMS` comes from the same release as the files, so the check finds a damaged or incomplete download. It does not find a release that was changed on purpose: whoever changed the files could change `SHA256SUMS` too.

Releases after v1.6.0 also carry a signed build provenance attestation for each file, made by the release workflow. With the [GitHub CLI](https://cli.github.com/) you can check that the program was built by that workflow from the release's tagged source:

    gh attestation verify gitfurl-v1.8.1-linux-x86_64 --repo undecuple/gitfurl \
      --signer-workflow undecuple/gitfurl/.github/workflows/release.yml

This needs a network connection to GitHub. v1.6.0 and earlier releases have no attestation.

Run the program from that folder, or put it on your PATH as `gitfurl` (the name used below).

The [install script](docs/user-guide.md#install-script) can also download and check the program for you, without sudo. It checks against the same release's `SHA256SUMS`, so it has the same limit. To read the script first:

    curl -fsSL https://raw.githubusercontent.com/undecuple/gitfurl/v1.8.1/install.sh -o install.sh &&
      less install.sh

After you have read it:

    sh install.sh --version v1.8.1

With `--run` you can preview a plan without installing gitfurl:

    sh install.sh --version v1.8.1 --run cli install /path/to/setup.exe --dry-run

### Nix (source checkout)

In the repository folder: `nix run .` starts the app, `nix build .` builds it, and `nix profile install .` installs it into your profile. The package includes PySide6 (for the booklet window; nixpkgs' PySide6 is the whole of Qt for Python, a large download), tkinter, the native cm, rolz, tor, grzip, bz3 (with bzip3's own library), precomp and mpz decoders (precomp rebuilds compressed pieces inside the files with the open LZ4 library, exactly as the archive describes them; mpz rebuilds MP3 files exactly), the icons and a menu entry. Wine, umu-run and optional tools such as bubblewrap are not included; put the ones you need on PATH. `nix run . -- cli doctor` shows whether the decoders are there.

### Use it

1. Run `gitfurl cli doctor`. It checks what is installed and changes nothing. You need Wine to run Setup or to create a prefix. Proton has its own needs; see the [user guide](docs/user-guide.md).
2. Start `gitfurl` with no arguments. It opens the booklet window on its **Build** page. (`gitfurl --classic` opens the classic window, the only window up to v1.6.0. It is deprecated and will be removed in a later release, after the booklet window has been used on a real desktop; see the [user guide](docs/user-guide.md#the-classic-window).)
3. **Pick your installer.** gitfurl names a new prefix after the game, or you choose an existing one under Advanced.
4. **Check the plan**, press **Build it**, read the approval and confirm.
5. Watch it build, then look at the result, the timeline and the log.

To see the same plan in a terminal without running anything: `gitfurl cli install /path/to/setup.exe --dry-run`.

**From a source checkout:** use Python 3.11 or newer, with PySide6 for the booklet window (`pip install PySide6-Essentials`, or `pip install .`, which installs it) or tkinter for the classic window. Without PySide6, gitfurl says so in one line and opens the classic window. In the repository folder, write `PYTHONPATH=src python -m gitfurl` where this page says `gitfurl`. The native module is optional there; see the [development guide](docs/development.md).

Text size, the window size and which window opens (**Window: Booklet (Qt) / Classic (deprecated)**) are in **Settings**. Adding gitfurl to your desktop menu and deleting a prefix both show a plan and ask first.

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## When you probably do not need it
- You are happy running Wine yourself.
- You want a game launcher or a game library. Gitfurl only handles the installer step.
- You want to run an installer you do not trust. A Wine prefix is not a sandbox, and gitfurl does not make an untrusted installer safe.

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## Read more
| Topic | Where |
|---|---|
| What it is for, every option, screenshots, the command line | [docs/user-guide.md](docs/user-guide.md) |
| Every command and option on one page, with recipes and shell completions (`gitfurl cli completions fish`) | [docs/cli.md](docs/cli.md) |
| What happens to an installer, stage by stage, on both routes | [docs/pipeline.md](docs/pipeline.md) |
| What it does and does not do; who it is for | [docs/scope.md](docs/scope.md) |
| Tested setups, known issues | [docs/status.md](docs/status.md) |
| How the core, app and progress reading fit together | [docs/architecture.md](docs/architecture.md), [docs/code-map.md](docs/code-map.md) (diagrams) |
| How the window and artwork should look; translations | [docs/design-system.md](docs/design-system.md), [docs/localization.md](docs/localization.md) |
| Building, tests, the sandbox wrapper, repository layout | [docs/development.md](docs/development.md), [docs/testing.md](docs/testing.md) |
| Docker image and compose file (experimental) | [docs/docker.md](docs/docker.md) |
| What is read from `/proc` and what is not | [SECURITY.md](SECURITY.md) |
| Pick an executable and prefix in Heroic or Faugus | [docs/launcher-handoff.md](docs/launcher-handoff.md) |
| Plans for later | [ROADMAP.md](ROADMAP.md) |

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## Privacy
Gitfurl itself never goes online: no network requests, no telemetry, no uploads. `install.sh` is separate from the app: when you run it, it downloads the release's program and `SHA256SUMS` from GitHub over HTTPS, and nothing else. Two other things can use the network: umu-run, which downloads its runtime the first time, and the installer itself. Gitfurl never writes to `~/.wine`. It keeps its own files here:
- Prefixes in `~/.local/share/gitfurl/prefixes/`, or in the games folder you choose in Settings (see the [user guide](docs/user-guide.md#the-games-folder)).
- Logs in `~/.local/state/gitfurl/logs/`, with each run's timeline beside its log (`.timeline.txt`), and a `.delete.log` when you delete a prefix. Before the setup's registry entries change a prefix's `system.reg` or `user.reg`, a copy of each goes into the log folder. These files are readable only by you; they can hold your user name and local paths, so remove those before sharing one, or share a scrubbed support report instead (`gitfurl cli report PREFIX`, or "Copy support report" in the window), which gitfurl only prints, copies or saves.
- View settings and the language in `~/.config/gitfurl/view.json`. Saved installation defaults and the games folder live in `~/.config/gitfurl/install-defaults.json`. Turning the scan switch saves that choice immediately.
- With `--link-names` on the Setup route: a staging folder of links in `~/.local/state/gitfurl/staging/`, removed after the run.
- Menu entries in `~/.local/share/applications/`, only when you ask: `gitfurl-PREFIX-NAME.desktop` files with `--apply-setup-entries`, and `gitfurl.desktop` (with a copy of the icon) from `cli desktop-entry`.

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## Community
[![Discord: join](docs/assets/badges/discord.svg)](https://discord.gg/W8fMT78Q7k)

Questions and discussion: the gitfurl forum on the [undecuple Discord server](https://discord.gg/W8fMT78Q7k). Bugs go to [GitHub issues](https://github.com/undecuple/gitfurl/issues/new/choose), security problems to [private advisories](SECURITY.md). Remove your user name and local paths from logs before posting them. Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## Related projects
[Wine](https://www.winehq.org/) (the compatibility layer gitfurl drives), [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) with [Proton](https://github.com/ValveSoftware/Proton) and [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom) (the optional runtime; gitfurl ships none of them) and [vim-tictoc](https://github.com/adonaldson/vim-tictoc) (the colour scheme). Gitfurl is not affiliated with these projects or with any software publisher.

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## Licence
Copyright (C) 2026 undecuple. GPL-3.0-or-later; see [LICENSE](LICENSE). The images in `assets/` and `docs/project-facts.svg` are generated by `tools/make_manual_assets.py`; the dividers and badges in `docs/assets/` are drawn by hand. Both are under the same licence. The licence covers gitfurl only, not any installer or software you run with it. The release program also contains third-party components (the Rust crates in the native module, CPython, Tcl/Tk and PyInstaller's bootloader) under their own licences, listed with their texts in [THIRD_PARTY.md](THIRD_PARTY.md).

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## AI use
Gitfurl's code, tests and documentation were written with AI assistance. Changes are reviewed before they are published, and merges, tags and releases are approved by hand. The code has not been audited by a security professional. See [SECURITY.md](SECURITY.md) for the project's security scope. Read the plan before you approve a run, and report problems through the issue forms.

<p align="center"><img src="docs/assets/divider-step.svg" width="660" alt=""></p>

## Disclaimer
Gitfurl comes with no warranty, as in section 15 of the GPL. You are responsible for what you run and for being authorised to use it. Names of other products belong to their owners; gitfurl is not affiliated with them. Running an installer can harm your system; a Wine prefix is not a sandbox.
