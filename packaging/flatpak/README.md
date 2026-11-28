# Flatpak prototype

This local build recipe packages the Gitfurl command line and Python decoders.
It uses Python from the Freedesktop runtime. The Rust module, graphical interface
and Wine or Proton integration are outside this prototype.

## Build from a committed checkout

Use an isolated test machine with Flatpak, Flatpak Builder,
`org.freedesktop.Platform//25.08` and `org.freedesktop.Sdk//25.08` already
installed. Run from the repository root. The staging step takes the package
source, license, manifest and launcher from the chosen commit.

```sh
set -eu
app_id=io.github.undecuple.gitfurl
revision=$(git rev-parse HEAD)
stage=$(mktemp -d)
mkdir "$stage/source"
git archive --format=tar -o "$stage/source.tar" "$revision" LICENSE src/gitfurl
tar -xf "$stage/source.tar" -C "$stage/source"
git archive --format=tar -o "$stage/recipe.tar" "$revision" \
    "packaging/flatpak/$app_id.json" packaging/flatpak/gitfurl-cli
tar -xf "$stage/recipe.tar" --strip-components=2 -C "$stage"
flatpak-builder --sandbox --disable-download --state-dir="$stage/cache" \
    --default-branch=prototype --repo="$stage/repo" "$stage/build" "$stage/$app_id.json"
flatpak build-bundle "$stage/repo" "$stage/gitfurl.flatpak" "$app_id" prototype
```

If the builder cannot mount its `rofiles-fuse` cache, add `--disable-rofiles-fuse`
to the `flatpak-builder` invocation. Keep `--sandbox` enabled.

## Verify folder access

Install the local bundle in the isolated test account with
`flatpak install --user --bundle --no-deps --no-related "$stage/gitfurl.flatpak"`.
Use `flatpak info --user --show-permissions "$app_id//prototype"` to check the app's
permissions, then run `flatpak run --user "$app_id//prototype" --version`. The manifest
grants no additional filesystem, network, display or D-Bus access and disables
inheritance of runtime permissions. See [Flatpak sandbox permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html).

Put a synthetic FreeArc archive named `sample.arc`, with one file in its index,
in a dedicated test folder that the test account can write to on the host.
Set `fixture_dir` to that folder's absolute path. The first dry run should refuse
the unreadable file. The second should read its index and preview extraction,
without needing a Wine prefix or writing output.

```sh
status=0
denied=$(flatpak run --user "$app_id//prototype" \
    extract "$fixture_dir/sample.arc" --prefix sample --dry-run 2>&1) || status=$?
test "$status" -eq 1
printf '%s\n' "$denied" | grep -F 'error: installer not found:'
preview=$(flatpak run --user --filesystem="$fixture_dir:ro" "$app_id//prototype" \
    extract "$fixture_dir/sample.arc" --prefix sample --dry-run)
printf '%s\n' "$preview" | grep -E 'archive: sample\.arc \([^,]+, 1 file\)'
```

In a sandbox shell launched with the same folder grant, check that creating a
file in the fixture folder fails and that a marker file confirmed to exist on
the host outside it is inaccessible. Verify that host command access is absent
and the sandbox uses a separate network namespace.

A graphical follow-up can start with a folder selection through the portal's
`OpenFile` method with `directory=true`. Check that Gitfurl can read sibling
archives from the returned folder and that writes to the folder fail. See the
[File Chooser portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.FileChooser.html).

For a Wine follow-up, verify that a packaged Wine can run a synthetic fixture in
an app-private prefix while host command access and network access stay disabled.

## Tested setup

On 2026-11-28 UTC, Flatpak 1.18.4 and Flatpak Builder 1.4.10 built and installed
the bundle on NixOS x86-64 with Freedesktop Platform and SDK 25.08. The build
used `--sandbox --disable-download --disable-rofiles-fuse`. The bundle reported
Gitfurl 1.5.0. With the read-only folder grant it previewed one synthetic archive
and extracted its one file byte for byte into its own prefix. Without the grant
the archive was unavailable. Writes to the test input folder, reads of a marker
outside it and host command invocation were denied. The process used a separate
network namespace. Wine and the folder portal were not tested.
