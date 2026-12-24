# Roadmap

Gitfurl handles local Windows installers on Linux. It previews a plan, uses a dedicated prefix, and keeps results local. See the [project scope](docs/scope.md) and [tested setups](docs/status.md).

## Available in v1.8.1

v1.8.0 added Survey a folder, plain hints when Setup fails, the install queue on the command line, the route card and keyboard access in the booklet window. v1.8.1 fixed the Inno log scrub.

- **Installation and extraction.** The CLI and both windows preview plans, unpack natively or run Setup with Wine or Proton. The booklet window opens by default. Runs keep a local log and record the result. The [test record](docs/testing.md) distinguishes completed synthetic runs from installer-start checks.
- **Pre-install scan and sandbox.** The optional ClamAV scan runs before installation. Wine Setup can opt into the bubblewrap sandbox. Native extraction has its own file checks. See the [user guide](docs/user-guide.md).
- **Linux x86-64 release.** The single-file build includes native `cm`, `rolz`, `tor`, `grzip`, `mpz` and `bz3` decoders and the precomp stage for supported LZ4 pieces. See the [v1.7.0 smoke checks](docs/testing.md#v170-release-build-2026-12-02-utc) and the earlier [v1.5.0 release checks](docs/testing.md#v150-release-build-2026-11-28-utc).
- **Package previews.** The doctor and Environment card show Debian and Ubuntu package advice. The installer plan shows the Wine preview when its route needs Wine.

## Available from source

- **Headless Compose.** A synthetic Wine install passed with Compose on rootless Docker Engine and Podman. A clean Debian 13 image passed the Wine smoke test. A separate Podman experiment completed with a staged Proton runtime. The stock image ships with Wine. See the [container notes](docs/docker.md).
- **Terminal plan preview.** The [curses preview](docs/cli.md#terminal-plan-preview-from-source) switches existing prefixes and displays the shared dry-run plan. The CLI and graphical app handle installation.
- **Window live log and text size.** The window follows the current run's local log and pauses updates when scrolled back. Text resizing was checked across all three pages and an open Help window. File, View and Help and the default window shortcuts were checked in nested niri. See the [window test record](docs/testing.md#roadmap-previews-2026-11-28-utc).
- **Launcher handoff.** The [manual guide](docs/launcher-handoff.md) shows how to identify the executable, prefix and runtime for Heroic and Faugus. Launcher runs remain unverified.

## In progress

- **Flatpak.** The [CLI prototype](packaging/flatpak/README.md) built and extracted a synthetic file in the Freedesktop 25.08 sandbox. Graphical folder selection and Wine inside Flatpak are the next checks.
- **Post-install scan.** An offline probe verified that ClamAV reads an opened file even when its path is replaced. The next step is to preview regular files created or changed within the dedicated prefix. The preview should identify excluded paths, including links and removed files. The scan should leave files in place and report separately from the installer result.
- **Desktop verification.** Menu, shortcut and text-size checks used virtual displays. Physical desktop checks and user-specific keybindings remain open.

## Planned

- **Installer dependencies.** The native route already lists local redistributables. The first prerequisite preview should list each file, its source and the intended prefix changes. Running a prerequisite would require a separate approval. A future Winetricks step would also show what it would download.
- **Launcher configuration.** Start with disposable profiles. A prototype should show the executable, prefix, runtime and configuration changes before writing and offer a way to undo the write.
- **Cover art.** Start with a user-selected local image. Remote lookup would send a title to a third party and needs a decision on network access. A future preview should show the title and recipient and explain credentials and attribution.
