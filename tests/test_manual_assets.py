"""Deterministic checked-in manual artwork and source layout."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from xml.etree import ElementTree as ET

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
