"""Deterministic checked-in manual artwork and source layout."""
import re
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest

SVG = "http://www.w3.org/2000/svg"


def load_generator():
    path = Path(__file__).resolve().parents[1] / "tools" / "make_manual_assets.py"
    spec = spec_from_file_location("make_manual_assets", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PUBLIC_WORDS = ("brick", "stud", "maintainer", "repack")


def palette():
    from gitfurl import theme
    return {value.upper() for value in vars(theme).values()
            if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value)}


def test_assets_reproduce_match_tracked_files_and_only_the_banner_moves():
    g = load_generator()
    first = g.assets()
    assert first == g.assets()
    for path, svg in first.items():
        root = ET.fromstring(svg)
        assert root.tag.endswith("svg"), path
        assert (g.ROOT / path).read_bytes() == svg.encode("utf-8"), path
        for banned in ("<image", "<animate", "<set", "<script", "href", "url(", "@import"):
            assert banned not in svg, (path, banned)
        if path != "assets/banner.svg":
            assert "<style" not in svg and "@keyframes" not in svg, path


def banner_css():
    svg = load_generator().banner()
    styles = re.findall(r"<style>(.*?)</style>", svg)
    assert len(styles) == 1
    return styles[0]


def test_banner_style_holds_only_animation_and_reduced_motion():
    css = banner_css()
    assert "@media (prefers-reduced-motion: reduce){*{animation:none !important}}" in css
    rest = css.replace("@media (prefers-reduced-motion: reduce){*{animation:none !important}}", "")
    frames = re.findall(r"@keyframes [a-z0-9]+\{((?:[^{}]*\{[^{}]*\})*)\}", rest)
    assert frames
    for body in frames:
        for props in re.findall(r"\{([^{}]*)\}", body):
            names = {part.split(":")[0] for part in props.split(";") if part}
            assert names <= {"transform", "opacity", "animation-timing-function"}, names
    rest = re.sub(r"@keyframes [a-z0-9]+\{(?:[^{}]*\{[^{}]*\})*\}", "", rest)
    for selector, props in re.findall(r"([^{}]+)\{([^{}]*)\}", rest):
        assert re.fullmatch(r"\.[a-z0-9]+(,\.[a-z0-9]+)*", selector), selector
        names = {part.split(":")[0] for part in props.split(";") if part}
        assert names <= {"animation", "transform-box", "transform-origin"}, names


def test_banner_static_state_is_the_unanimated_composition():
    g = load_generator()

    def drawn(svg):
        root = ET.fromstring(svg)
        return [(node.tag, {k: v for k, v in node.attrib.items() if k != "class"}, node.text)
                for node in root.iter() if not node.tag.endswith(("}g", "}style"))
                or (node.tag.endswith("}g") and "class" not in node.attrib)]

    assert drawn(g.banner()) == drawn(g.banner(animated=False))
    animated = set(re.findall(r'class="([a-z0-9]+)"', g.banner()))
    assert animated == set(g.ANIMATED)


def test_artwork_uses_only_palette_colours_and_their_face_tints():
    g = load_generator()
    base = palette()
    colours = base | {g.lit_face(c).upper() for c in base} | {g.shaded_face(c).upper()
                                                              for c in base}
    for path, svg in g.assets().items():
        used = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}\b", svg)}
        assert used <= colours, (path, used - colours)


def test_red_marks_only_what_is_new():
    g = load_generator()
    for path, svg in g.assets().items():
        for node in ET.fromstring(svg).iter():
            if node.attrib.get("stroke") == g.t.WORKSHOP_RED:
                assert node.attrib.get("fill") == "none", path
            assert node.attrib.get("fill") != g.t.WORKSHOP_RED, path


def test_house_grows_one_stage_at_a_time_in_its_accents():
    g = load_generator()
    parts = [(1, g.FOUNDATION), (2, g.WALLS[0]), (2, g.WALLS[1]), (3, g.ROOF), (3, g.DOOR)]
    for stage in range(4):
        art = g.house(100, stage, mark=False)
        for first, colour in parts:
            assert (f'fill="{colour}"' in art) == (stage >= first), (stage, colour)
    assert g.t.WORKSHOP_RED not in g.house(100, 2, mark=False)
    assert all((f'stroke="{g.NUMBER}"' in g.house(100, n)) == (n < 3) for n in range(4))
    for colour in (g.FOUNDATION, *g.WALLS, g.ROOF):
        assert g.lit_face(colour) in g.house(100, 3)


def test_new_piece_hovers_with_an_arrow_and_earlier_pieces_sit_in_place():
    g = load_generator()

    def first_y(art, colour):
        path = re.search(r'<path d="M[-\d.]+ ([-\d.]+)[^"]*" fill="' + colour + '"', art)
        return float(path.group(1))

    lift = g.HOVER * g._FIT
    walls_new, walls_set = g.house(100, 2), g.house(100, 3)
    assert abs(first_y(walls_set, g.WALLS[0]) - first_y(walls_new, g.WALLS[0]) - lift) < .05
    assert first_y(walls_new, g.FOUNDATION) == first_y(walls_set, g.FOUNDATION)
    assert walls_new.count(f'stroke="{g.t.WORKSHOP_RED}"') == 1
    assert walls_new.count(f'fill="{g.BOX}" stroke="{g.INK}"') == 1  # the small down-arrow


def knob_tops(art, colour):
    """Knob tops of one colour: the ellipses filled with its lit tone."""
    return len(re.findall(rf'<ellipse [^>]*fill="{colour}"', art))


def test_every_piece_has_knobs_and_none_is_drawn_under_a_seated_piece():
    g = load_generator()
    found, blue, lime, roof = (g.lit_face(c) for c in (g.FOUNDATION, *g.WALLS, g.ROOF))
    total = len(g.FOUNDATION_KNOBS)
    covered = sum(g._under_walls(*k) for k in g.FOUNDATION_KNOBS)
    assert covered == len(g.WALL_KNOBS) > 0
    # Each piece carries knobs while it is the top piece or hovering.
    assert knob_tops(g.house(100, 1), found) == total
    hovering_walls = g.house(100, 2)
    assert knob_tops(hovering_walls, found) == total          # still visible under the gap
    assert knob_tops(hovering_walls, blue) == knob_tops(hovering_walls, lime) == 4
    assert knob_tops(g.house(100, 3), roof) == len(g.ROOF_KNOBS) > 0
    # Seated: knobs under the piece above are not drawn; the ledge keeps its knobs.
    seated = g.house(100, 3, seated=True)
    assert knob_tops(seated, found) == total - covered
    assert knob_tops(seated, blue) == knob_tops(seated, lime) == 0
    assert knob_tops(seated, roof) == len(g.ROOF_KNOBS)
    assert knob_tops(g.house(100, 2, seated=True), found) == total - covered
    # A hovering piece shows one socket for each knob it will sit on.
    sockets = re.findall(r'<ellipse [^>]*fill="none"', hovering_walls)
    assert len(sockets) == len(g.WALL_KNOBS)


def test_public_artwork_and_readme_avoid_retired_words():
    g = load_generator()
    texts = [*g.assets().values(), (g.ROOT / "README.md").read_text(encoding="utf-8")]
    for content in texts:
        for word in PUBLIC_WORDS:
            assert word not in content.lower()


def test_readme_images_exist():
    g = load_generator()
    readme = (g.ROOT / "README.md").read_text(encoding="utf-8")
    for src in re.findall(r'<img src="(?!https?:)([^"]+)"', readme):
        assert (g.ROOT / src).is_file(), src


def test_social_preview_keeps_the_size_github_needs():
    root = ET.fromstring(load_generator().social())
    assert (root.attrib["width"], root.attrib["height"]) == ("1280", "640")
    assert root.attrib["viewBox"] == "0 0 1280 640"


def test_cover_and_facts_number_their_steps_and_show_progress():
    g = load_generator()
    for svg, steps, page in ((g.banner(), 3, 1), (g.social(), 3, 1), (g.facts(), 4, 2)):
        root = ET.fromstring(svg)
        words = [node.text for node in root.iter(f"{{{SVG}}}text")]
        light = [node.text for node in root.iter(f"{{{SVG}}}text")
                 if node.attrib["font-weight"] == "300"]
        assert light == [str(n) for n in range(1, steps + 1)]
        assert words[-1] == str(page)


def test_needed_box_lists_counts_for_each_part():
    g = load_generator()
    box, width, _ = g.needed(0, 0, [(1, g.installer), (2, g.archive)])
    root = ET.fromstring(f'<svg xmlns="{SVG}">{box}</svg>')
    assert [node.text for node in root.iter(f"{{{SVG}}}text")] == ["1x", "2x"]
    assert root[0].attrib["width"] == f"{width:g}"


def test_icon_tiles_cover_exactly_the_g_glyph():
    g = load_generator()
    from gitfurl.pixelfont import BIG
    root = ET.fromstring(g.icon())
    cells = sum(line.count("X") for line in BIG["g"])
    tiles = [r for r in root.iter(f"{{{SVG}}}rect") if r.attrib["fill"] not in
             (g.t.CHARCOAL, g.t.FOREST_SLATE)]
    covered = sum(round((float(r.attrib["width"]) + 6) / 40) for r in tiles)
    assert covered == cells
    assert root.find(f"{{{SVG}}}circle") is None


def test_project_facts_retains_safety_and_four_steps():
    svg = load_generator().facts()
    for text in (
        "Choose an installer", "Prepare a space", "Review and approve", "Follow the build",
        "Gitfurl does not find, download or include installers.",
        "Use only trusted installers; a Wine prefix is not isolation.",
        "Compatibility with particular installers is unverified.",
        "A successful exit does not prove the program works.",
    ):
        assert text in svg


@pytest.mark.parametrize("output", ["0.50.0\n", "resvg 0.50.0\n"])
def test_social_export_accepts_pinned_renderer_version(monkeypatch, tmp_path, output):
    g = load_generator()
    monkeypatch.setattr(g.subprocess, "check_output", lambda *args, **kw: output)
    run = Mock(return_value=Mock(stderr=""))
    monkeypatch.setattr(g.subprocess, "run", run)
    g.render_social_png(tmp_path)
    run.assert_called_once()
    assert "--skip-system-fonts" in run.call_args.args[0]


@pytest.mark.parametrize("output", ["0.49.0", "resvg 0.50.1"])
def test_social_export_rejects_other_renderer_versions(monkeypatch, tmp_path, output):
    g = load_generator()
    monkeypatch.setattr(g.subprocess, "check_output", lambda *args, **kw: output)
    run = Mock()
    monkeypatch.setattr(g.subprocess, "run", run)
    with pytest.raises(SystemExit, match="Use resvg 0.50.0"):
        g.render_social_png(tmp_path)
    run.assert_not_called()


def test_brand_fonts_use_quoted_css_family_names():
    g = load_generator()
    for brand in (g.banner(), g.social(), g.facts()):
        root = ET.fromstring(brand)
        for node in root.iter("{http://www.w3.org/2000/svg}text"):
            family = node.attrib["font-family"]
            assert family.startswith(("'Exo 2', ", "'Open Sans', "))


def test_social_export_refuses_renderer_diagnostics(monkeypatch, tmp_path):
    g = load_generator()
    monkeypatch.setattr(g.subprocess, "check_output", lambda *args, **kw: "0.50.0")
    run = Mock(return_value=Mock(stderr="Warning: No match for font-family"))
    monkeypatch.setattr(g.subprocess, "run", run)
    with pytest.raises(SystemExit, match="Unexpected social artwork renderer diagnostics"):
        g.render_social_png(tmp_path)


def test_app_house_stages_are_square_textless_and_packaged():
    g = load_generator()
    art = g.app_art()
    assert len(art) == 6
    for path, svg in art.items():
        root = ET.fromstring(svg)
        assert root.attrib["viewBox"] == "0 0 100 100"
        assert not any(node.tag.endswith(("text", "title")) for node in root.iter())
        assert f'fill="{g.PAGE}"' not in svg  # transparent: no page behind the house
        red = f'stroke="{g.t.WORKSHOP_RED}"' in svg
        assert red == (not path.endswith("-plain.svg")), path
    pyproject = (g.ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"art/*.svg"' in pyproject
    assert g.house(100, 2, seated=True) != g.house(100, 2, mark=False)


def test_hover_arrow_is_the_same_size_and_right_of_the_hovering_piece():
    g = load_generator()
    sizes = []
    for stage in (2, 3):
        art = g.house(100, stage)
        arrows = [d for d in re.findall(rf'<path d="([^"]+)" fill="{g.BOX}" stroke="{g.INK}"', art)
                  if d.count("L") == 6]  # the seven-point arrow, not the window glass
        assert len(arrows) == 1
        xs = [float(v) for v in re.findall(r"[ML]([-\d.]+) ", arrows[0])]
        red = re.search(rf'<path d="([^"]+)" fill="none" stroke="{g.t.WORKSHOP_RED}"', art)
        red_xs = [float(v) for v in re.findall(r"[ML]([-\d.]+) ", red.group(1))]
        assert min(xs) > max(red_xs)
        sizes.append(round(max(xs) - min(xs), 2))
    assert sizes[0] == sizes[1]
