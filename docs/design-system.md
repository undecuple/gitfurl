# Design

How the window, the install page and the project artwork should look and behave. This page also holds the artwork commands and the checks for a release candidate. Translations are in [localization.md](localization.md).

## Direction
- The window reads like a clear instruction booklet: warm, calm and precise.
- All artwork is original. It shows an abstract installer console built from simple pieces. It must not copy any toy maker's artwork or suggest an affiliation.
- Clarity, accessibility and the safety checks come before decoration. Artwork never replaces text or real measurements.

## Colours
The colours are defined once in `src/gitfurl/theme.py`. Use those names; do not copy hex values into other files.

| Role | Colour | `theme.py` name |
|---|---|---|
| Window shell | #222B29 | `CHARCOAL` |
| Secondary surface | #303C37 | `FOREST_SLATE` |
| Primary action | #FACC30 | `PRIMARY_ACTION` |
| Primary action, hover | #FFE06B | `PRIMARY_HOVER` |
| Selected option (fill, text) | #E4F2F6, #00678F | `WORKSHOP_STAGE`, `SELECTION_INK` |
| Completed step (not used by the window now) | #A4D7C2 | `MINT_SAGE` |
| Text on dark surfaces | #FAF2E5 | `CREAM` |
| Errors and warnings on dark surfaces | #F3A49A | `CORAL` |
| Instruction paper | #F5EBD9 | `PAPER` |
| Paper text, secondary paper text | #37483F, #646C60 | `PAPER_TEXT`, `PAPER_MUTED` |
| Paper border (decorative) | #D6CBB8 | `PAPER_BORDER` |

Illustration pieces use the Workshop accents: red #E23839, yellow #FACC30, blue #158FC2, orange #F65A1D, lime #9BC837, on the pale-blue stage #E4F2F6.

Rules:
- Labels on yellow buttons are charcoal.
- Status colours (success, warning, error) stay separate from artwork colours. Never show status through artwork colour alone.
- On light paper, use the paper status colours (`PAPER_OK`, `PAPER_WARNING`, `PAPER_ERROR`).
- Body text needs a contrast of 4.5:1; focus rings and other meaningful non-text parts need 3:1. `theme.TEXT_PAIRS` lists every pair and the tests check them.
- The block-built g icon keeps its own colours.

## Fonts
- Headings: Exo 2. Body and controls: Open Sans. Then Noto Sans, Roboto and the system's fonts (`theme.py`).
- Press Start 2P was for the numbered step markers of the guided pages, which are gone; the window no longer uses it. Never use it for paragraphs or instructions.
- The app ships Exo 2, Open Sans and Press Start 2P with their OFL notices (`src/gitfurl/fonts/`). On Linux, `fonts_local.py` registers them for the gitfurl process only, before Tk starts. Nothing is installed system-wide or downloaded.
- Raw logs use a monospace font.

## Layout and controls
- Spacing: 4, 8, 12, 16 and 24 px. Type sizes: 9, 10, 12 and 22 pt (caption, body, lead, title).
- Text wraps and pages scroll. Avoid fixed widths that cut off translated text. Keep the main actions visible at the smallest window size (900 x 620).
- Buttons are square, raised blocks with explicit labels. Every control works from the keyboard and shows a visible focus ring. A disabled action says why.

## Install page
- The installer page is one page with all its controls. There are no guided pages, page turns or Previous/Next buttons.
- Show only the choices the route can honour. Interactive Setup stays available for scripts gitfurl cannot control.
- Changed inputs make the old plan invalid. Run always opens the normal approval.
- Stop stays available while a run is going.

## Motion
- The only motion is the mouse-wheel glide. Reduce motion turns it off.
- Nothing delays Stop or hides a warning.

## Language
- Settings > Window has a Language row: English, Español, Русский. The choice is saved in `view.json`.
- For now it translates only that row's note. The rest of the window is in English. See [localization.md](localization.md).
- There is no first-run guide. The booklet window opens on Build and the classic window opens on Library.

## Progress illustration
- `build_progress.py` shows the installer console filling up as gitfurl's own unpack writes measured bytes (`build_progress.PIECES` pieces in all).
- The last piece and the lit terminal are kept for a run that finished successfully. A stopped or failed run never shows a complete console.
- When the amount of work is unknown (for example Setup under Wine), no pieces are added. The illustration never invents a percentage.

## Artwork
The README banner, the social preview and the Project Facts sheet are drawn as pages of a building-instruction booklet, in gitfurl's own subject: a house assembled in gitfurl's stages. The app's progress pictures still use the model in `src/gitfurl/assembly_art.py`.

- One flat page (`theme.PAPER`), white boxes (`theme.PAPER_INPUT`) and colours only from `theme.py`.
- One large, light step number per step; a small white "needed" box with a thin dark border and counts ("2x"); a thin red outline (`theme.WORKSHOP_RED`) around what a step adds; hollow arrows between stages; a thin progress bar with a small page number along the bottom.
- The subject is one house built in gitfurl's stages: the prefix is a `FOREST_SLATE` foundation, the game's files are flat `WORKSHOP_BLUE` and `WORKSHOP_LIME` wall panels, and a `WORKSHOP_ORANGE` roof with an open `WORKSHOP_YELLOW` door and a window with a play triangle means it is ready to play. The pieces are chunky blocks in simple 30-degree isometric: each shows a lit top face (its colour mixed 35 % toward `PAPER_INPUT`), the front face in the colour itself and a shaded side (mixed 25 % toward `CHARCOAL`), derived in code by `lit_face()` and `shaded_face()`. Every piece has short round knobs on its top face, on a regular grid (the foundation 6 x 4, each wall block 2 x 2, one row on the roof's flat ridge cap); each knob is a small cylinder with a lit top and a shaded side band. A hovering piece shows dashed sockets over the knobs it will sit on, and knobs under a seated piece are not drawn, so only the top piece and the foundation's ledge show them. In each step the new piece hovers just above its place with a small down-arrow, and a red line about 1.75 times the normal weight traces its outer edge (inner edges stay `CHARCOAL`); earlier pieces sit in place. Until the roof is on, a faint dashed outline previews the finished house; the walls already have their door and window openings. Each step number sits directly above-left of its drawing. The cover's main line is the tagline "Windows installers on Linux, made child’s play", with the subline "Your installer. Your plan. Snap it together." The "needed" box shows the installer and archives in `WORKSHOP_BLUE` and the prefix folder in `FOREST_SLATE`. `WORKSHOP_RED` is only for the "what's new" outlines; step numbers stay muted.
- Almost no text, square corners and no decoration. Only the README banner moves.
- All artwork is generated from Python and fixed data: no randomness, no diffusion-generated images, no external images, no timestamps or machine paths.

    PYTHONPATH=src python tools/make_manual_assets.py              # write the SVG files
    PYTHONPATH=src python tools/make_manual_assets.py --check      # check the tracked SVG files
    PYTHONPATH=src python tools/make_manual_assets.py --social-png # render only assets/social-preview.png
    PYTHONPATH=src python tools/make_manual_assets.py --png        # also the icon PNGs, src/gitfurl/icon.png and the favicon

- `tools/make_assets.py` runs the same generator.
- The SVG files written are `assets/banner.svg`, `assets/social-preview.svg`, `assets/icon.svg` and `docs/project-facts.svg`.
- The same generator writes the app's house stages to `src/gitfurl/art/`: `house-1.svg` to `house-3.svg` (the new piece hovering with a red outline) and `house-1-plain.svg` to `house-3-plain.svg` (every piece seated, no red). They are square (viewBox 0 0 100 100), transparent and have no text; they ship as package data and `--check` covers them.
- The PNG exports need resvg 0.50.0. The social PNG is rendered with only the three bundled fonts. `--png` also needs ImageMagick (`magick`) for the favicon. Use `--social-png` when only the cover changed, so the icons stay as they are.
- CI's `artwork` job checks the SVG files, renders the social PNG twice with a pinned resvg and fails if either render differs from the tracked PNG.
- The banner has a 7.5-second CSS animation (no script, no SMIL; only transform and opacity): the foundation, walls and roof land in turn, each red trace shows while its piece falls, the hover arrows fade, the door swings open, the progress bar fills in three steps, the finished house holds and the loop restarts. Without animation (resvg, `prefers-reduced-motion`) it shows the static state: each new piece hovering with its red trace and arrow. The social preview, Project Facts and the app SVGs are static. The cover (banner and social preview) is page 1 and Project Facts page 2. Keep every safety statement on Project Facts.
- The icon is the block-letter g in flat apricot tiles on a forest-slate plate.
- The README's dividers in `docs/assets/` are small SVGs (written once by a short script, then kept as files; `--check` does not cover them) in the booklet's block style: side-on blocks with a lit top face, round knobs (a shaded band under a lit top) and a shaded side, in the workshop colours with thin `CHARCOAL` lines. `divider-blocks.svg` (five blocks clicked together in two rows) sits under the header, `divider-step.svg` (one knobbed part in a white callout box, then a yellow step arrow) before each section and `divider-parts.svg` (a white parts callout: "1x", "2x", "1x" drawn as strokes beside knobbed parts, on a dashed parts-bag edge) before Getting started. They are 660 x 48, use only `theme.py` colours and no fonts, and their side lines are `PAPER_MUTED`, which reads on GitHub's light and dark pages.
- The README's static badges are block-shaped SVGs in `docs/assets/badges/` (licence, platform, python, runtime, Discord): a `CHARCOAL` label and a coloured part, each with knobs along the top edge, a lit top line and a darker bottom edge. Text uses `Verdana,DejaVu Sans,sans-serif` at 11 px (the message bold) with `textLength`, so no font is shipped; the message ink is whichever of white or `CHARCOAL` contrasts more (licence blue 4.0:1, platform lime 7.4:1, python yellow 9.5:1, runtime red 4.3:1, Discord 4.6:1; the label 14.5:1). The CI and release badges need live data, so they stay shields.io flat-square badges with the `CHARCOAL` label; the release badge is `WORKSHOP_ORANGE`.
- Browsers may show SVG text in another installed font, even when the SVG bytes match.
- The GitHub social-preview setting is separate from the tracked PNG and must be changed by hand.
- Screenshots come from the real app with synthetic data and no private paths. Label mock-ups as mock-ups.

## Accessibility
- Keep keyboard navigation, visible focus, contrast, reduced motion, text scaling, resizing and wrapping.
- Check Spanish and Russian text length in the Language row.
- Tk does not expose widgets to screen readers. On main (not yet released), offscreen booklet tests check accessible names and descriptions, keyboard focus order and visible focus. Real screen-reader and desktop behavior remain unverified.
- Avoid clutter, icon-only controls for important actions, fake progress and unexplained jargon.

## Checks for a release candidate
- Run Ruff and pytest with the versions CI pins. Run the classic window tests under Xvfb and the booklet suite offscreen (with Xvfb for its classic fallback test). Then look at real desktop layouts at 900 x 620 and 1300 x 860, at every text size.
- Check keyboard navigation, reduced motion, the Language row in all three languages, the run approval, Stop, and the final status and log. Use synthetic fixtures, not a real installer.
- Run `nix flake check` and `nix build .#gitfurl`, and note the architecture.
- Run the release workflow as a build-only dry run (see [development.md](development.md#release-build-dry-run)). On a fresh configuration, check that the booklet opens on Build and the classic window opens on Library, with no guide. The workflow runs the offscreen Qt self-test, then checks that each window stays open for 6 seconds under Xvfb. Check layouts on a desktop separately.
- Compare the tracked artwork with the generator output, and look at the README animation and its reduced-motion picture.
