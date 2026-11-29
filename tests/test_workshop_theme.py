"""Workshop controls remain legible and distinct from semantic status colours."""
from gitfurl import theme


def test_primary_and_selection_contrast():
    for fill in (theme.PRIMARY_ACTION, theme.PRIMARY_HOVER, theme.WORKSHOP_STAGE):
        assert theme.contrast_ratio(theme.CHARCOAL, fill) >= 4.5
    assert theme.contrast_ratio(theme.SELECTION_INK, theme.WORKSHOP_STAGE) >= 4.5
    for surface in theme.PAPER_SURFACES:
        assert theme.contrast_ratio(theme.SELECTION_INK, surface) >= 3
        assert theme.contrast_ratio(theme.CHARCOAL, surface) >= 3
    assert theme.contrast_ratio(theme.WORKSHOP_BLUE, theme.BG) >= 3


def test_status_and_primary_are_independent():
    assert theme.AMBER == theme.SAND == "#F2C58A"
    assert theme.RED == theme.CORAL == "#F3A49A"
    assert theme.CYAN == theme.MINT_SAGE == "#A4D7C2"
    assert theme.PRIMARY_ACTION != theme.AMBER


def test_preferred_installed_fonts():
    families = {"Open Sans", "Exo 2", "Noto Sans"}
    assert theme.preferred_font(families, 10) == "Open Sans"
    assert theme.preferred_font(families, 22, True) == "Exo 2"
    assert theme.preferred_font(families, 12, True) == "Exo 2"
    assert theme.preferred_font({"noto sans"}, 10) == "noto sans"
    assert theme.preferred_font({"DejaVu Sans"}) == "DejaVu Sans"
    assert theme.preferred_font(set()) == "sans-serif"
