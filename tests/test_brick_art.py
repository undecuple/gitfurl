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
