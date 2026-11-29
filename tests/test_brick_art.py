from xml.etree import ElementTree as ET

from gitfurl.brick_art import HEIGHT, MILESTONES, MODEL, WIDTH, scene, svg_group


def test_model_is_bounded_and_has_supported_bricks():
    assert len(MODEL) > 8
    assert tuple(sorted(MILESTONES)) == MILESTONES
    assert len(MILESTONES) == 5 and MILESTONES[-1] == len(MODEL)
    occupied = []
    for brick in MODEL:
        cells = {(x, y) for x in range(brick.x, brick.x + brick.w)
                 for y in range(brick.y, brick.y + brick.d)}
        if brick.z:
            supports = set().union(*(c for top, c in occupied
                                     if abs(top - brick.z) < .01))
            assert cells & supports
        occupied.append((brick.z + brick.h, cells))
    for count in range(len(MODEL) + 1):
        for kind, points, _fill, _outline in scene(count):
            assert kind in ("polygon", "oval")
            assert all(0 <= x <= WIDTH for x in points[::2])
            assert all(0 <= y <= HEIGHT for y in points[1::2])


def test_svg_scene_is_parseable_and_deterministic():
    for count in range(len(MODEL) + 1):
        art = svg_group(count)
        assert art == svg_group(count)
        assert len(ET.fromstring("<svg>" + art + "</svg>")) == len(scene(count))


def test_terminal_highlight_requires_the_complete_model():
    assert scene(len(MODEL)-1, lit=True) == scene(len(MODEL)-1)
    assert scene(len(MODEL), lit=True) != scene(len(MODEL))


def test_svg_palette_is_opt_in_and_keeps_layout():
    original = ET.fromstring("<svg>" + svg_group(len(MODEL), lit=True) + "</svg>")
    palette = {MODEL[0].color: "#123456"}
    bright = ET.fromstring("<svg>" + svg_group(len(MODEL), lit=True, palette=palette) + "</svg>")
    def omit_paint(nodes):
        return [
            (node.tag, {key: value for key, value in node.attrib.items()
                        if key not in ("fill", "stroke")}) for node in nodes
        ]
    assert omit_paint(bright) == omit_paint(original)
    assert ET.tostring(bright) != ET.tostring(original)
    assert ET.tostring(original) == ET.tostring(
        ET.fromstring("<svg>" + svg_group(len(MODEL), lit=True) + "</svg>"))


def test_tk_workshop_uses_bright_art_palette():
    from unittest.mock import Mock, call

    from gitfurl import theme
    from gitfurl.brick_art import APP_MILESTONES, APP_MODEL, draw_canvas

    canvas = Mock()
    canvas.winfo_width.return_value = WIDTH
    canvas.winfo_height.return_value = HEIGHT
    draw_canvas(canvas, APP_MILESTONES[-1], lit=True)

    shapes = scene(APP_MILESTONES[-1], theme.WORKSHOP_STAGE, lit=True, model=APP_MODEL)
    for kind, method in (("polygon", canvas.create_polygon), ("oval", canvas.create_oval)):
        assert method.call_args_list == [
            call(*points, fill=fill, outline=outline, width=.7)
            for shape, points, fill, outline in shapes if shape == kind
        ]


def test_app_model_has_full_support_and_no_overlaps():
    from gitfurl.brick_art import APP_MILESTONES, APP_MODEL

    occupied = set()
    tops = set()
    assert len(APP_MILESTONES) == 5
    assert APP_MILESTONES[-1] == len(APP_MODEL)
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
    for count in range(len(APP_MODEL) + 1):
        for kind, points, _fill, _outline in scene(count, model=APP_MODEL):
            assert kind in ("polygon", "oval")
            assert all(0 <= x <= WIDTH for x in points[::2])
            assert all(0 <= y <= HEIGHT for y in points[1::2])
    assert scene(len(APP_MODEL)-1, lit=True, model=APP_MODEL) == scene(
        len(APP_MODEL)-1, model=APP_MODEL)
    assert scene(len(APP_MODEL), lit=True, model=APP_MODEL) != scene(
        len(APP_MODEL), model=APP_MODEL)


def test_painter_draws_foreground_rail_after_adjacent_option_brick():
    from gitfurl.brick_art import APP_MODEL, paint_order

    # The orange piece ends at x=8. The red rail begins there and is
    # closer to the camera, despite its lower x+y origin.
    rail, option = APP_MODEL[2], APP_MODEL[5]
    assert option.x + option.w == rail.x
    assert option.z == rail.z
    for count in range(1, len(APP_MODEL) + 1):
        pieces = APP_MODEL[:count]
        ordered = list(paint_order(pieces))
        assert len(ordered) == len(pieces)
        assert set(ordered) == set(pieces)
        assert ordered == list(paint_order(pieces))
        if option in pieces:
            assert ordered.index(option) < ordered.index(rail)


def test_painter_keeps_supports_before_supported_bricks():
    from gitfurl.brick_art import APP_MODEL, paint_order

    ordered = list(paint_order(APP_MODEL))
    for brick in APP_MODEL:
        for support in APP_MODEL:
            if (abs(support.z + support.h - brick.z) < .01
                    and support.x < brick.x + brick.w and brick.x < support.x + support.w
                    and support.y < brick.y + brick.d and brick.y < support.y + support.d):
                assert ordered.index(support) < ordered.index(brick)
