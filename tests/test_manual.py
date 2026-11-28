"""Guided pages preserve widget state and never grant execution approval."""
from gitfurl.manual import STEPS, ManualPages, can_advance, may_run


def test_navigation_guards():
    assert len(STEPS) == 5
    assert not can_advance(0, False, False)
    assert can_advance(0, True, False)
    assert not can_advance(1, True, False, space_ok=False)
    assert can_advance(1, True, False, space_ok=True)
    assert can_advance(2, True, False)
    assert not can_advance(3, True, False)
    assert not can_advance(1, True, True)
    assert [may_run(page, True) for page in range(5)] == [False, False, False, True, False]
    assert all(may_run(page, False) for page in range(5))


def test_controller_retains_widget_values():
    class Widget:
        def __init__(self, parent, value):
            self.master = parent
            self.value = value
            self.visible = True

        def pack_info(self):
            return {"fill": "x"}

        def pack_forget(self):
            self.visible = False

        def pack(self, **_options):
            self.visible = True

    class Parent:
        def pack_slaves(self):
            return widgets

    class Canvas:
        def yview_moveto(self, _position):
            pass

    parent = Parent()
    widgets = [Widget(parent, i) for i in range(6)]
    manual = ManualPages([[w] for w in widgets[:5]], Canvas(), widgets[5])
    manual.guided = True
    manual.display()
    assert [w.visible for w in widgets] == [True, False, False, False, False, True]
    assert not manual.move(1, installer_ok=False, busy=False)
    assert manual.move(1, installer_ok=True, busy=False)
    assert widgets[1].visible and not widgets[0].visible
    widgets[1].value = "changed"
    assert not manual.move(1, installer_ok=True, busy=True)
    manual.start()
    assert manual.page == 4 and widgets[4].visible
    manual.guided = False
    manual.display()
    assert all(w.visible for w in widgets)
    assert widgets[1].value == "changed"
