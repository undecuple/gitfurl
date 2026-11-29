<p align="center">
  <img src="assets/banner.svg" alt="gitfurl — your installer, your build; animated installer console assembly" width="660">
</p>

<h1 align="center">gitfurl</h1>

<p align="center"><b>Run a Windows installer you already have on Linux, in its own Wine environment, with a plan you approve first.</b></p>

<p align="center">
  <a href="https://github.com/undecuple/gitfurl/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/undecuple/gitfurl/ci.yml?branch=main&label=CI&labelColor=222B29&style=flat-square" alt="CI status"></a>
  <a href="https://github.com/undecuple/gitfurl/releases/latest"><img src="https://img.shields.io/github/v/release/undecuple/gitfurl?label=release&color=E9A66C&labelColor=222B29&style=flat-square" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-GPL--3.0--or--later-F2C58A?labelColor=222B29&style=flat-square" alt="Licence: GPL-3.0-or-later"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-F5EBD9?labelColor=222B29&style=flat-square" alt="Python 3.11 or newer">
  <img src="https://img.shields.io/badge/platform-Linux-A4D7C2?labelColor=222B29&style=flat-square" alt="Platform: Linux">
  <img src="https://img.shields.io/badge/runtime-Wine%20%7C%20Proton-E9A66C?labelColor=222B29&style=flat-square" alt="Runtime: Wine, optional Proton">
</p>

<p align="center"><a href="#getting-started">Getting started</a> · <a href="docs/user-guide.md">User guide</a> · <a href="docs/status.md">Status and known issues</a> · <a href="#ai-use">AI use</a> · <a href="#community">Community</a> · <a href="https://github.com/undecuple/gitfurl/issues/new/choose">Report a bug</a></p>

<p align="center"><img src="docs/assets/divider-frame.svg" width="660" alt=""></p>

Gitfurl is a Linux app with a graphical window and a command line. You supply a Windows installer. Gitfurl shows the plan and uses a dedicated prefix.

- **Choose the route.** Gitfurl can unpack supported FreeArc archives on the native route. Otherwise it plans to run Setup through Wine or, if selected, Proton through umu-run. The plan explains its choice and lists the steps that apply.
- **Follow the run.** The Activity card and `--progress` show work as it happens. The timeline is available during the run and afterwards in **Last run** or with `gitfurl cli log PREFIX`.
- **Review optional steps.** You can scan before a run, choose the native destination, review archive name mappings, or ask the native route to apply supported registry entries and shortcuts. See the [user guide](docs/user-guide.md) for requirements and limits.
- **Share a report on request.** The timeline's **Copy support report** action and `gitfurl cli report PREFIX` produce a scrubbed report for you to review before sharing.

<p align="center">
  <a href="docs/project-facts.svg">
    <img src="docs/project-facts.svg" alt="Project Facts instruction pamphlet: four assembly steps, what gitfurl does and its limits" width="660">
  </a>
</p>

> **Current release: [v1.5.0](https://github.com/undecuple/gitfurl/releases/tag/v1.5.0).** The Linux x86-64 build includes the native cm and rolz decoders. CI checked the bundled decoders and that the graphical process reached its six-second timeout under Xvfb. Compatibility with any particular installer is unverified. See [tested setups and known issues](docs/status.md).

![The Library page: a list of Wine prefixes](docs/screenshot.png)

*The Library page with demo prefixes (empty folders), under the File, View and Help menus. No installer was run to make this picture. More pictures are in the [user guide](docs/user-guide.md).*

*This screenshot shows the earlier release interface. The manual redesign is under development; current screenshots will be replaced after graphical validation.*

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## Getting started

### Get it

Download all four files from the [v1.5.0 release](https://github.com/undecuple/gitfurl/releases/tag/v1.5.0) into one folder: the Linux x86-64 program, `SHA256SUMS`, `THIRD_PARTY.md`, and `BUNDLED.txt`. In that folder:

    sha256sum -c SHA256SUMS &&
      chmod +x gitfurl-v1.5.0-linux-x86_64 &&
      ./gitfurl-v1.5.0-linux-x86_64 cli doctor

Continue only if the checksum command reports all three files as OK. The manifest and files come from the same release, so this checks download integrity. Run the program from that folder or put it on your PATH as `gitfurl`, as used below.

The [install script](docs/user-guide.md#install-script) can also fetch and check the program without sudo. To review the script first:

    curl -fsSL https://raw.githubusercontent.com/undecuple/gitfurl/v1.5.0/install.sh -o install.sh &&
      less install.sh

After a successful download and review:

    sh install.sh --version v1.5.0

With `--run` you can try a plan without installing gitfurl:

    sh install.sh --version v1.5.0 --run cli install /path/to/setup.exe --dry-run

### Nix (source checkout)

From the repository directory, `nix run .` launches the application, `nix build .` builds it, and `nix profile install .` installs it into your profile. The package includes tkinter, the native cm and rolz decoders, icons and a desktop entry. Wine, umu-run and optional tools such as bubblewrap remain separate; put the ones you need on PATH. To check the packaged decoders without running an installer, use `nix run . -- cli doctor`.

### Use it

1. Run `gitfurl cli doctor` to check the environment. Wine is the default for Setup and prefix creation. Proton and the other runtime tools have separate requirements in the [user guide](docs/user-guide.md).
2. Open `gitfurl` with no arguments. Create or open a dedicated prefix in the library, then pick the installer.
3. Read the plan and its route, select the run action, and confirm when ready.
4. Check the result, timeline, and local log. You can preview the same plan from a terminal with `gitfurl cli install /path/to/setup.exe --dry-run`.

If you run from a source checkout instead, use Python 3.11 or newer with tkinter for the window. From the repository directory, replace `gitfurl` in the examples with `PYTHONPATH=src python -m gitfurl`. The native module is optional from source. See the [development guide](docs/development.md) for the Nix shell and native build.

Text size, reduced motion, and remembering the window size are in **View** and **Settings > Window**. Optional desktop menu setup and permanent prefix deletion each show an approval plan. See the [user guide](docs/user-guide.md).

<p align="center"><img src="docs/assets/divider-stripe.svg" width="660" alt=""></p>

## When you probably do not need it
- If you are happy running Wine yourself, you do not.
- Gitfurl is for the installer step. It is **not** a game launcher or a library manager, and it does not claim to run any particular installer.
- Wine prefixes are not sandboxes. Gitfurl makes the run visible and tidy; it does not make an untrusted installer safe.

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## Read more
| Topic | Where |
|---|---|
| What it is for, every option, screenshots, the command line | [docs/user-guide.md](docs/user-guide.md) |
| Every command and option on one page, with recipes | [docs/cli.md](docs/cli.md) |
| What happens to an installer, stage by stage, on both routes | [docs/pipeline.md](docs/pipeline.md) |
| What it does and does not do; who it is for | [docs/scope.md](docs/scope.md) |
| Tested setups, known issues | [docs/status.md](docs/status.md) |
| How the core, app and progress reading fit together | [docs/architecture.md](docs/architecture.md), [docs/code-map.md](docs/code-map.md) (diagrams) |
| Building, tests, the sandbox wrapper, repository layout | [docs/development.md](docs/development.md), [docs/testing.md](docs/testing.md) |
| Docker image and compose file (experimental) | [docs/docker.md](docs/docker.md) |
| What is read from `/proc` and what is not | [SECURITY.md](SECURITY.md) |
| Pick an executable and prefix in Heroic or Faugus | [docs/launcher-handoff.md](docs/launcher-handoff.md) |
| Plans for later | [ROADMAP.md](ROADMAP.md) |

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## Privacy
Nothing goes online from gitfurl itself: no network requests, no telemetry, no uploads. The one exception is `install.sh`, which is not part of the app: when you run it yourself, it downloads the release's program and `SHA256SUMS` from GitHub (over HTTPS) and nothing else. Two other things you start yourself can use the network: umu-run downloading its runtime on first use, and anything the installer does. Nothing is written to `~/.wine`. Gitfurl keeps its own files here:
- Prefixes in `~/.local/share/gitfurl/prefixes/`.
- Logs in `~/.local/state/gitfurl/logs/`, with each run's timeline beside its log (`.timeline.txt`), and a `.delete.log` when you delete a prefix. Before the setup's registry entries change a prefix's `system.reg` or `user.reg`, a copy of each goes into the log folder. These files are readable only by you; they can hold your user name and local paths, so remove those before sharing one, or share a scrubbed support report instead (`gitfurl cli report PREFIX`, or "Copy support report" in the window), which gitfurl only prints, copies or saves.
- View settings in `~/.config/gitfurl/view.json`.
- With `--link-names` on the Setup route: a staging folder of links in `~/.local/state/gitfurl/staging/`, removed after the run.
- Menu entries in `~/.local/share/applications/`, only when you ask: `gitfurl-PREFIX-NAME.desktop` files with `--apply-setup-entries`, and `gitfurl.desktop` (with a copy of the icon) from `cli desktop-entry`.

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## Community
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/W8fMT78Q7k)

Questions and discussion: the gitfurl forum on the [undecuple Discord server](https://discord.gg/W8fMT78Q7k). Bugs go to [GitHub issues](https://github.com/undecuple/gitfurl/issues/new/choose), security problems to [private advisories](SECURITY.md). Remove your user name and local paths from logs before posting them. Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## Related projects
[Wine](https://www.winehq.org/) (the compatibility layer gitfurl drives), [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) with [Proton](https://github.com/ValveSoftware/Proton) and [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom) (the optional runtime; gitfurl ships none of them) and [vim-tictoc](https://github.com/adonaldson/vim-tictoc) (the colour scheme). Gitfurl is not affiliated with these projects or with any software publisher.

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## Licence
Copyright (C) 2026 undecuple. GPL-3.0-or-later; see [LICENSE](LICENSE). The images in `assets/` are generated by `tools/make_assets.py` and `tools/make_manual_assets.py` and are under the same licence. The licence covers gitfurl only, not any installer or software you run with it. The release program also contains third-party components (the Rust crates in the native module, CPython, Tcl/Tk and PyInstaller's bootloader) under their own licences, listed with their texts in [THIRD_PARTY.md](THIRD_PARTY.md).

<p align="center"><img src="docs/assets/divider-rule.svg" width="660" alt=""></p>

## AI use
Gitfurl's code, tests and documentation were developed with AI assistance under the maintainer's direction. Changes are reviewed before publication, and the maintainer approves merges, tags and releases. The code has not been audited by a security professional. See [SECURITY.md](SECURITY.md) for the project’s security scope. Read the plan before you approve a run, and report problems through the issue forms.

<p align="center"><img src="docs/assets/divider-stripe.svg" width="660" alt=""></p>

## Disclaimer
Gitfurl comes with no warranty, as in section 15 of the GPL. You are responsible for what you run and for being authorised to use it. Names of other products belong to their owners; gitfurl is not affiliated with them. Running an installer can harm your system; a Wine prefix is not a sandbox.
