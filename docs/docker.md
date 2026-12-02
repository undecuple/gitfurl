# Running gitfurl in a container

Status: **experimental**. Headless synthetic installs passed with Docker Compose on rootless Podman and rootless Docker Engine. See [What has been tested](#what-has-been-tested).

## What it is for
A container gives you a second layer around a Windows installer: its own filesystem, no network, your installer folder mounted read-only, and prefixes and logs kept in a container volume instead of Gitfurl's usual host folders.

## What it does not do
- It is **not** a security guarantee. A container shares your kernel. The installer is a Windows program run through Wine as an ordinary user inside it; treat an untrusted installer as untrusted.
- Wine prefixes are still not sandboxes. The container is what limits the damage.
- Nothing in the image includes an installer, game files or keys. `.dockerignore` excludes them.

## Use
With Docker Compose, set `INSTALLER_DIR` to the directory containing your installer:

    export INSTALLER_DIR="$HOME/Downloads/my-installer"
    docker compose build
    docker compose run --rm --pull never cli doctor
    docker compose run --rm --pull never cli install /installer/setup.exe --prefix demo \
        --create-prefix --no-memory-limit --dry-run
    docker compose run --rm --pull never cli install /installer/setup.exe --prefix demo \
        --create-prefix --no-memory-limit --progress

Read the plan before confirming the last command. This image has no user systemd
session, so the example switches off Gitfurl's own systemd memory limit. The run
still uses the Compose service's container settings.

The `cli` service supplies Gitfurl's `cli` argument and starts a private virtual
display for each run. The container init keeps `xvfb-run` below PID 1 so it can
receive Xvfb's readiness signal. It needs no host `DISPLAY`. To use the `gui`
service, run this from a graphical session with `DISPLAY` set:

    docker compose --profile gui run --rm --pull never gui

The `gui` service mounts your X11 socket. That lets a program in the container see and control your other windows. Use it only with software you are willing to run that way.

## Settings in the compose file
- `network_mode: none`: no network at all, including for the installer.
- `read_only: true` keeps the image filesystem read-only. The temporary filesystems at `/tmp` and `/run/user/1000` give Xvfb and Debian Wine room for their sockets. Neither is a host mount.
- `cap_drop: ALL` and `no-new-privileges`: no extra privileges.
- `/installer` is read-only. `/work` is a volume holding prefixes, logs and the home folder.

## Limits
- The image has Wine only. Proton and umu-launcher are not in it.
- Wayland-only sessions need XWayland for the `gui` service.
- The image has no PySide6: the `gui` service opens the classic window (`GITFURL_UI=tk` in the Dockerfile), not the booklet window. The classic window is deprecated, so the service prints the deprecation line on each start; what the image does once the classic window is removed is not decided yet.
- The image is large (Wine, 32-bit libraries).

## Synthetic smoke test

On a Linux x86-64 machine with Python, a MinGW-w64 C cross-compiler and an
already built `gitfurl:dev` image:

    python3 tools/container_smoke.py --engine podman

To use the local Docker daemon at `/var/run/docker.sock`, pass `--engine docker`.
Use `--image` to select a different local image or `--cc` to select the cross-compiler.

The [smoke script](../tools/container_smoke.py) compiles a small Windows program that writes one known marker file.
It presents the install plan, checks the prefix is still absent after the dry
run, then approves only this synthetic fixture. It checks the marker and the
mode of the run log. The container has no network, pulls no image, and uses
temporary storage for its prefix and logs. The installer fixture is mounted
read-only and is removed when the test exits.

## What has been tested

On 2026-11-28 UTC, rootless Podman 6.1.4 ran the smoke script with the Gitfurl
v1.5.0 source and the updated entrypoint mounted read-only over a previously
built Debian Wine image. The dry run left the prefix absent. The approved
synthetic installer exited with status 0 and wrote the expected marker. The
run log was mode `0600`. Without the container-only `/run/user/1000` mount,
Debian Wine could not create its socket directory or initialize the prefix
under the read-only root.

An earlier rootless Podman check on 2026-11-16 built the Debian 13 image,
ran `cli doctor`, and kept the window open for five seconds under a virtual
display.

Docker Compose 2.40.3 validated the default configuration and the GUI profile
with `DISPLAY` unset. With the
same cached image, Compose's `cli` service ran the synthetic smoke test on a
private rootless Podman 6.1.4 endpoint. The dry run left the prefix absent and
the detached run approved with `--yes` exited 0 with the expected marker and a
`0600` log. In a foreground terminal, declining at the prompt left no prefix.
Approving a separate run produced the marker and a private log. Networking was
disabled.

A separate clean image build used the committed Dockerfile and Debian 13. The
new image passed the synthetic smoke script under rootless Podman, then passed
the Compose dry run and approved install under rootless Docker Engine 29.9.3.
Docker used a temporary local daemon with `overlay2`, the `cgroupfs` option, and
no networking. The dry run left no prefix. The install exited 0, wrote the marker
and left a `0600` log.

A separate rootless Podman experiment used read-only mounts for GE-Proton11-7
and umu-launcher 1.4.4, a private copy of Steam Linux Runtime 4, and `/work` as
the working directory. Steam's nested runtime refused to start from `/app`.
With `/work`, the synthetic installer exited 0, wrote the marker and left a
`0600` log. The container kept its read-only root, dropped capabilities,
no-new-privileges setting and disabled networking. The experiment used an
explicit keep-ID user namespace and private Xvfb display. Desktop GUI and
third-party installers remain unverified.
