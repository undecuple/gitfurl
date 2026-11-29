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


def test_workshop_lights_require_the_complete_model():
    assert scene(len(MODEL)-1, lit=True) == scene(len(MODEL)-1)
    assert scene(len(MODEL), lit=True) != scene(len(MODEL))


def test_svg_palette_is_opt_in_and_keeps_layout():
    original = ET.fromstring("<svg>" + svg_group(len(MODEL), lit=True) + "</svg>")
    palette = {MODEL[0].color: "#9BC837"}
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

    from gitfurl.brick_art import WORKSHOP_PALETTE, draw_canvas

    canvas = Mock()
    canvas.winfo_width.return_value = WIDTH
    canvas.winfo_height.return_value = HEIGHT
    draw_canvas(canvas, MILESTONES[-1], lit=True)

    shapes = scene(MILESTONES[-1], lit=True, palette=WORKSHOP_PALETTE)
    for kind, method in (("polygon", canvas.create_polygon), ("oval", canvas.create_oval)):
        assert method.call_args_list == [
            call(*points, fill=fill, outline=outline, width=.7)
            for shape, points, fill, outline in shapes if shape == kind
        ]
