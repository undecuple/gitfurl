from unittest.mock import Mock
from xml.etree import ElementTree as ET

from gitfurl.assembly_art import (
    APP_MILESTONES,
    APP_MODEL,
    HEIGHT,
    WIDTH,
    _decimal,
    draw_canvas,
    paint_order,
    scene,
    svg_group,
)


def test_model_pieces_rest_on_supports_without_overlaps():
    assert tuple(sorted(APP_MILESTONES)) == APP_MILESTONES
    assert APP_MILESTONES[-1] == len(APP_MODEL)
    occupied, tops = set(), set()
    for b in APP_MODEL:
        z, h = round(b.z / .4), round(b.h / .4)
        assert abs(b.z - z * .4) < .001
        assert h in (1, 3) and abs(b.h - h * .4) < .001
        assert 0 <= b.x < b.x + b.w <= 10
        assert 0 <= b.y < b.y + b.d <= 8
        for x in range(b.x, b.x + b.w):
            for y in range(b.y, b.y + b.d):
                if z:
                    assert (x, y, z) in tops
                for k in range(z, z + h):
                    assert (x, y, k) not in occupied
                    occupied.add((x, y, k))
                tops.add((x, y, z + h))


def test_every_stage_stays_inside_the_picture():
    for count in range(len(APP_MODEL) + 1):
        for kind, points, _fill, _outline in scene(count):
            assert kind in ("polygon", "oval")
            assert all(0 <= x <= WIDTH for x in points[::2])
            assert all(0 <= y <= HEIGHT for y in points[1::2])


def test_terminal_highlight_requires_the_complete_model():
    assert scene(len(APP_MODEL) - 1, lit=True) == scene(len(APP_MODEL) - 1)
    assert scene(len(APP_MODEL), lit=True) != scene(len(APP_MODEL))


def test_svg_scene_is_parseable_and_deterministic():
    for count in range(len(APP_MODEL) + 1):
        art = svg_group(count)
        assert art == svg_group(count)
        assert len(ET.fromstring("<svg>" + art + "</svg>")) == len(scene(count))


def test_decimal_rounds_half_away_from_zero_for_both_signs():
    assert _decimal(1.234) == "1.23"
    assert _decimal(-1.234) == "-1.23"
    assert _decimal(1.235) == "1.24"
    assert _decimal(-1.235) == "-1.24"
    assert _decimal(-0.001) == "0.00"
    assert _decimal(12) == "12.00"


def test_canvas_drawing_is_cleared_and_fits_any_canvas_size():
    for width, height in ((WIDTH, HEIGHT), (2 * WIDTH, HEIGHT), (WIDTH // 2, 3 * HEIGHT)):
        canvas = Mock()
        canvas.winfo_width.return_value = width
        canvas.winfo_height.return_value = height
        draw_canvas(canvas, len(APP_MODEL), lit=True)
        canvas.delete.assert_called_once_with("all")
        calls = canvas.create_polygon.call_args_list + canvas.create_oval.call_args_list
        assert len(calls) == len(scene(len(APP_MODEL)))
        for c in calls:
            assert all(-.01 <= x <= width + .01 for x in c.args[::2])
            assert all(-.01 <= y <= height + .01 for y in c.args[1::2])


def test_painter_draws_foreground_rail_after_adjacent_option_piece():
    # The orange piece ends at x=8. The red rail begins there and is
    # closer to the camera, despite its lower x+y origin.
    rail, option = APP_MODEL[2], APP_MODEL[5]
    assert option.x + option.w == rail.x
    assert option.z == rail.z
    for count in range(1, len(APP_MODEL) + 1):
        pieces = APP_MODEL[:count]
        ordered = list(paint_order(pieces))
        assert sorted(map(APP_MODEL.index, ordered)) == list(range(count))
        if option in pieces:
            assert ordered.index(option) < ordered.index(rail)


def test_painter_keeps_supports_before_supported_pieces():
    ordered = list(paint_order(APP_MODEL))
    for piece in APP_MODEL:
        for support in APP_MODEL:
            if (abs(support.z + support.h - piece.z) < .01
                    and support.x < piece.x + piece.w and piece.x < support.x + support.w
                    and support.y < piece.y + piece.d and piece.y < support.y + support.d):
                assert ordered.index(support) < ordered.index(piece)
