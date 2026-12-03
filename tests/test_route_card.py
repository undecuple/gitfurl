"""The route card's model (planview.route_card), which the booklet window lays out: the
native route possible or not (and why, in one line), the methods that keep it out with their
status, and what Setup under Wine/Proton does. Synthetic installers and archives only;
nothing is run."""

import unittest
from unittest import mock

try:
    from farc_writer import F
    from test_method_status import several_blocks
    from test_native_offer import fmp3_blocks, precomp_blocks
    from test_route import Base, lzma_blocks, no_process
except ImportError:  # python -m unittest tests.test_route_card
    from tests.farc_writer import F
    from tests.test_method_status import several_blocks
    from tests.test_native_offer import fmp3_blocks, precomp_blocks
    from tests.test_route import Base, lzma_blocks, no_process

from gitfurl import farc, planview
from gitfurl.farc_codecs import NATIVE_MODULE_LINE
from gitfurl.route import RouteChoice


class CardModelTests(Base):
    def card(self, *options, setup_instead=False, titles=(), runtime="wine",
             unattended=False, **kw):
        det, choice, err = planview.window_route(self.setup, "p1", setup_instead=setup_instead,
                                                 setup_options=list(options), env=self.env,
                                                 **kw)
        self.assertIsNone(err)
        return planview.route_card(choice, runtime=runtime, titles=titles,
                                   unattended=unattended)

    def test_native_possible_and_chosen(self):
        self.arc("NAME-01.bin", lzma_blocks())
        with no_process():
            card = self.card()
        self.assertEqual((card.chosen, card.native_state), ("native", planview.NATIVE_YES))
        self.assertEqual(card.native_line, planview.CARD_NATIVE_DOES)
        self.assertEqual((card.methods, card.offer, card.details), ((), False, ""))
        self.assertIn("Setup runs under Wine", card.setup_line)

    def test_native_possible_not_chosen_offers_the_switch(self):
        self.arc("NAME-01.bin", lzma_blocks())
        with no_process():
            card = self.card("showing what the installer changed", runtime="proton",
                             titles=["'Show changes'", "'Runtime for Setup: Proton'"])
        self.assertEqual((card.chosen, card.native_state, card.offer),
                         ("setup", planview.NATIVE_YES, True))
        self.assertEqual(card.native_line,
                         "Not chosen: 'Show changes' and 'Runtime for Setup: Proton' need Setup.")
        self.assertIn("gitfurl could unpack these archives itself", card.details)
        self.assertIn("Setup runs under Proton", card.setup_line)

    def test_refused_methods_named_planned_needs_setup_and_unknown(self):
        self.arc("NAME-01.bin", several_blocks())
        card = self.card()
        self.assertEqual((card.chosen, card.native_state, card.offer),
                         ("setup", planview.NATIVE_NO, False))
        self.assertEqual(card.native_line, "The archives use a method gitfurl does not decode.")
        self.assertEqual([(m.name, m.status) for m in card.methods],
                         [("lolz", "needs-setup"), ("msc", "needs-setup"),
                          ("rzs", "needs-setup"), ("zstd", "needs-setup"), ("", "")])
        self.assertEqual(card.methods[1].words, "not decoded; Setup would be used")
        self.assertEqual(card.methods[-1].words, farc.KIND_UNKNOWN)
        self.assertTrue(card.methods_scroll)  # five rows: the table scrolls
        self.assertTrue(card.details.startswith("The native route is not possible:"))
        self.assertNotIn("secretname", repr(card))
        # no method is planned at present; a planned one reads as planned, from the same table
        with mock.patch.dict(farc.METHOD_STATUS, {"lolz": farc.STATUS_PLANNED}):
            card = self.card()
        self.assertEqual((card.methods[0].name, card.methods[0].status, card.methods[0].words),
                         ("lolz", "planned", "not decoded yet; support is being worked on"))
        self.assertEqual(card.methods[1].status, "needs-setup")

    def test_only_unknown_methods(self):
        self.arc("NAME-01.bin", ([("secretname", [F("a.dat", b"x")])], ("",)))
        card = self.card("showing what the installer changed", titles=["'Show changes'"])
        self.assertEqual(card.native_state, planview.NATIVE_NO)
        self.assertEqual([(m.name, m.status, m.words) for m in card.methods],
                         [("", "", farc.KIND_UNKNOWN)])
        self.assertFalse(card.methods_scroll)
        self.assertNotIn("secretname", repr(card))

    def test_a_single_named_method_through_setup_only_options(self):
        self.arc("NAME-01.bin", fmp3_blocks())
        card = self.card("showing what the installer changed", titles=["'Show changes'"])
        self.assertEqual([(m.name, m.status) for m in card.methods], [("fmp3", "needs-setup")])
        self.assertFalse(card.offer)

    def test_bad_index_crc(self):
        self.arc("NAME-01.bin", ([("storing", [F("a.txt", b"hello")])], ("",)),
                 bad_desc_crc=True)
        card = self.card()
        self.assertEqual(card.native_state, planview.NATIVE_NO)
        self.assertEqual(card.native_line, "An archive's table of contents fails its checksum.")
        self.assertEqual(card.methods, ())
        self.assertIn("footer descriptor failed its CRC check", card.details)
        self.assertNotIn("--accept-bad-index-crc", card.details)  # the window's words
        with no_process():
            card = self.card(accept_bad_index_crc=True)
        self.assertEqual(card.chosen, "native")

    def test_filename_cannot_supply_a_refusal_reason(self):
        self.arc("native decoder module does not handle-01.bin",
                 ([("storing", [F("a.txt", b"hello")])], ("",)), bad_desc_crc=True)
        for options in ((), ("showing what the installer changed",)):
            with self.subTest(options=options), no_process():
                card = self.card(*options)
                self.assertEqual(card.native_line,
                                 "An archive's table of contents fails its checksum.")
                self.assertNotIn(NATIVE_MODULE_LINE, card.details)

    def test_card_lists_methods_after_an_earlier_checksum_refusal(self):
        self.arc("NAME-01.bin", ([("storing", [F("a.txt", b"a")])], ("",)),
                 bad_desc_crc=True)
        self.arc("NAME-02.bin", fmp3_blocks())
        self.arc("NAME-03.bin", ([("msc", [F("b.dat", b"b")])], ("",)))
        with no_process():
            card = self.card()
        self.assertEqual(card.native_line, "An archive's table of contents fails its checksum.")
        self.assertEqual([row.name for row in card.methods], ["fmp3", "msc"])

    def test_native_module_missing(self):
        self.arc("NAME-01.bin", precomp_blocks())
        with mock.patch("gitfurl.xtool.lz4_available", return_value=False):
            card = self.card()
        self.assertEqual(card.native_state, planview.NATIVE_NO)
        self.assertEqual(card.native_line, "gitfurl's native module is not installed.")
        self.assertEqual(card.methods, ())
        self.assertIn(NATIVE_MODULE_LINE, card.details)

    def test_you_chose_setup(self):
        self.arc("NAME-01.bin", lzma_blocks())
        card = self.card(setup_instead=True, unattended=True)
        self.assertEqual((card.chosen, card.native_state, card.offer),
                         ("setup", planview.NATIVE_UNCHECKED, False))
        self.assertIn("without its own windows", card.setup_line)

    def test_no_route_no_card(self):
        self.assertIsNone(planview.route_card(None))
        self.assertIsNone(planview.route_card(RouteChoice("unsupported", "gitfurl", ("x",))))

    def test_method_rows(self):
        rows = planview.method_rows(("fmp3", "msc"), True)
        self.assertEqual([(r.name, r.status) for r in rows],
                         [("fmp3", "needs-setup"), ("msc", "needs-setup"), ("", "")])
        self.assertFalse(planview.RouteCard("setup", "x", "", "", rows).methods_scroll)


if __name__ == "__main__":
    unittest.main()
