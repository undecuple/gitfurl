from gitfurl.page_turn import PageTurn, fold_geometry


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
