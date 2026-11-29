from gitfurl.page_turn import (PageTurn, drag_committed, drag_fraction, fold_geometry,
                               leaf_geometry)


def test_fold_direction_and_bounds():
    assert fold_geometry(500, 300, 0, 1) == (500, 0)
    assert fold_geometry(500, 300, 1, 1) == (0, 0)
    assert fold_geometry(500, 300, 0, -1) == (0, 0)
    assert fold_geometry(500, 300, 1, -1) == (500, 0)
    edge, fold = fold_geometry(500, 300, 0.5, 1)
    assert edge == 250 and 0 < fold <= 75


def test_reduced_motion_needs_no_tk_widget():
    turn = PageTurn(object())
    turn.play(1, True, lambda: None)
    assert not turn.running
    assert turn.timer is None
    turn.cancel()


def test_leaf_hinge_is_fixed_and_directions_mirror():
    for n in range(21):
        t = n / 20
        hinge, edge, curl = leaf_geometry(1000, 600, t, 1)
        other_hinge, other_edge, other_curl = leaf_geometry(1000, 600, t, -1)
        assert hinge == other_hinge == 500
        assert abs(edge + other_edge - 1000) < .00001
        assert abs(curl - other_curl) < .00001
        assert 0 <= edge <= 1000
        assert 0 <= curl <= abs(edge - hinge)
    assert leaf_geometry(1000, 600, 0, 1)[:2] == (500, 1000)
    assert leaf_geometry(1000, 600, 1, 1)[:2] == (500, 0)


def test_drag_threshold_and_direction():
    assert drag_fraction(600, 500, 500, 1) == .2
    assert drag_fraction(600, 700, 500, 1) == 0
    assert drag_fraction(100, 200, 500, -1) == .2
    assert drag_fraction(600, 0, 500, 1) == 1
    assert not drag_committed(.449)
    assert drag_committed(.45)
