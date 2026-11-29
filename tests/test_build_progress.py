from gitfurl.build_progress import BRICKS, LABELS, brick_count


def test_measured_progress_reserves_completion_brick():
    assert brick_count("measured", 0, 100) == 0
    assert brick_count("measured", 50, 100) == BRICKS // 2
    assert brick_count("measured", 100, 100) == BRICKS - 1
    assert brick_count("measured", 200, 100) == BRICKS - 1
    assert brick_count("measured", -1, 100) == 0
    assert brick_count("measured", 100, 0) == 0


def test_unknown_progress_never_invents_bricks():
    assert brick_count("working", 100, 100) == 0
    assert brick_count("failed", 100, 100) == 0
    assert brick_count("attention", 100, 100) == 0
    assert brick_count("complete") == BRICKS
    assert "unknown" in LABELS["working"]
    assert "program not tested" in LABELS["complete"]
