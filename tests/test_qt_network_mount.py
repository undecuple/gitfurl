"""The Qt window's approval carries the plan's note for an installer on a network mount, on
both routes. The mount table is faked (gamesfolder.MOUNTINFO); no mount is made and nothing
connects. Offscreen (or under xvfb-run -a). Skipped when PySide6 is not installed."""

import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
except ImportError:  # python -m unittest tests.test_qt_network_mount
    from tests.test_qt_parity import ParityBase

from gitfurl import gamesfolder
from gitfurl.qt import window as qw

NOTE = "This installer is on a network mount (sshfs). Reading it may be slow"


def setUpModule():
    qw.application()


class NetworkMountTests(ParityBase):
    def setUp(self):
        super().setUp()
        table = self.base / "mountinfo"
        point = os.path.realpath(self.src).replace(" ", "\\040")
        table.write_text("22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw\n"
                         f"40 22 0:40 / {point} rw,relatime shared:9 - fuse.sshfs "
                         "otherpc:/srv/games rw\n")
        patcher = mock.patch.object(gamesfolder, "MOUNTINFO", table)
        patcher.start()
        self.addCleanup(patcher.stop)

    def approval(self):
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        return self.full(self.dialog("Install this game?"))

    def test_native_route_approval(self):
        self.assertIn(NOTE, self.approval())

    def test_wine_route_approval(self):
        self.win.opts.setup_instead = True
        self.assertIn(NOTE, self.approval())

    def test_a_local_folder_gives_no_note(self):
        gamesfolder.MOUNTINFO.write_text(
            "22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw\n")
        self.assertNotIn("network mount", self.approval())


if __name__ == "__main__":
    unittest.main()
