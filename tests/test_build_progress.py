from gitfurl.build_progress import PIECES, LABELS, piece_count


def test_measured_progress_reserves_completion_piece():
    assert piece_count("measured", 0, 100) == 0
    assert piece_count("measured", 50, 100) == PIECES // 2
    assert piece_count("measured", 100, 100) == PIECES - 1
    assert piece_count("measured", 200, 100) == PIECES - 1
    assert piece_count("measured", -1, 100) == 0
    assert piece_count("measured", 100, 0) == 0


def test_unknown_progress_never_invents_pieces():
    assert piece_count("working", 100, 100) == 0
    assert piece_count("failed", 100, 100) == 0
    assert piece_count("attention", 100, 100) == 0
    assert piece_count("complete") == PIECES
    assert "unknown" in LABELS["working"]
    assert "program not tested" in LABELS["complete"]
