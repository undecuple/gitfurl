"""Deterministic checked-in manual artwork and source layout."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest

from gitfurl.brick_art import APP_MODEL, MODEL


def load_generator():
    path = Path(__file__).resolve().parents[1] / "tools" / "make_manual_assets.py"
    spec = spec_from_file_location("make_manual_assets", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_assets_reproduce_and_aliases_match():
    g = load_generator()
    first = g.assets()
    assert first == g.assets()
    assert MODEL is APP_MODEL
    for path, svg in first.items():
        assert ET.fromstring(svg).tag.endswith("svg"), path
        assert "<image" not in svg
        assert (g.ROOT / path).read_bytes() == svg.encode("utf-8"), path
    assert first["assets/banner.svg"] == first["assets/manual-banner.svg"]
    assert first["assets/social-preview.svg"] == first["assets/manual-social-preview.svg"]
    assert first["docs/project-facts.svg"] == first["docs/manual-project-facts.svg"]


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
