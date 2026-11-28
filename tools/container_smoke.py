"""Run a generated Windows fixture in an existing, isolated gitfurl image."""
import argparse
from pathlib import Path
import subprocess
import tempfile


FIXTURE_SOURCE = r"""
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

void smoke(void)
{
    static const char marker[] = "gitfurl container smoke\n";
    DWORD count = 0;
    HANDLE file = CreateFileA("C:\\gitfurl-smoke.txt", GENERIC_WRITE, 0, NULL,
                              CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE)
        ExitProcess(2);
    BOOL written = WriteFile(file, marker, sizeof marker - 1, &count, NULL);
    BOOL closed = CloseHandle(file);
    ExitProcess(written && closed && count == sizeof marker - 1 ? 0 : 3);
}
"""

CHECK = r"""
test "$(id -u)" = 1000
prefix=/work/data/gitfurl/prefixes/container-smoke
set -- cli install /installer/setup.exe --route wine --prefix container-smoke \
    --create-prefix --no-memory-limit
gitfurl-entrypoint "$@" --dry-run
test ! -e "$prefix"
gitfurl-entrypoint "$@" --yes
printf '%s\n' 'gitfurl container smoke' | cmp - "$prefix/drive_c/gitfurl-smoke.txt"
set -- /work/state/gitfurl/logs/container-smoke-*.log
test "$#" = 1
test -f "$1"
test ! -L "$1"
test "$(stat -c %a "$1")" = 600
printf '%s\n' 'Verified synthetic installer output and a private run log.'
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("podman", "docker"), default="podman")
    parser.add_argument("--image", default="gitfurl:dev", help="an already built image")
    parser.add_argument("--cc", default="x86_64-w64-mingw32-gcc", help="Windows C cross-compiler")
    args = parser.parse_args()
    if args.image.startswith("-"):
        parser.error("image must be an image name or ID")
    engine = (["podman", "--remote=false"] if args.engine == "podman" else
              ["docker", "--host", "unix:///var/run/docker.sock"])
    with tempfile.TemporaryDirectory(prefix="gitfurl-container-smoke-") as tmp:
        root = Path(tmp)
        fixture = root / "fixture"
        fixture.mkdir()
        fixture.chmod(0o755)  # The container runs as a different UID.
        source = root / "smoke.c"
        source.write_text(FIXTURE_SOURCE, encoding="ascii")
        installer = fixture / "setup.exe"
        subprocess.run([
            args.cc, "-s", "-Os", "-nostdlib", "-fno-stack-protector", "-Wl,--entry,smoke",
            "-o", str(installer), str(source), "-lkernel32",
        ], check=True)
        installer.chmod(0o555)
        subprocess.run([
            *engine, "run", "--rm", "--pull=never", "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--tmpfs=/tmp", "--tmpfs=/work:mode=1777",
            "--tmpfs=/run/user/1000:mode=1777,noexec,nosuid,nodev",
            "--volume", f"{fixture}:/installer:ro", "--env", "HEADLESS=1",
            "--entrypoint", "/bin/sh", args.image, "-eu", "-c", CHECK,
        ], check=True)


if __name__ == "__main__":
    main()
