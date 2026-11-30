# Design

How the window, the guided pages and the project artwork should look and behave. This page also holds the artwork commands and the checks for a release candidate. Translations are in [localization.md](localization.md).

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
| Primary action, current step | #FACC30 | `PRIMARY_ACTION` |
| Primary action, hover | #FFE06B | `PRIMARY_HOVER` |
| Selected option (fill, text) | #E4F2F6, #00678F | `WORKSHOP_STAGE`, `SELECTION_INK` |
| Completed step | #A4D7C2 | `MINT_SAGE` |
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
- Press Start 2P is only for the numbered step markers, never for paragraphs or instructions.
- The app ships Exo 2, Open Sans and Press Start 2P with their OFL notices (`src/gitfurl/fonts/`). On Linux, `fonts_local.py` registers them for the gitfurl process only, before Tk starts. Nothing is installed system-wide or downloaded.
- Raw logs use a monospace font.

## Layout and controls
- Spacing: 4, 8, 12, 16 and 24 px. Type sizes: 9, 10, 12 and 22 pt (caption, body, lead, title).
- Text wraps and pages scroll. Avoid fixed widths that cut off translated text. Keep the main actions visible at the smallest window size (900 x 620).
- Buttons are square, raised blocks with explicit labels. Every control works from the keyboard and shows a visible focus ring. A disabled action says why.

## Guided pages
"Guided pages" is an optional view of the installer page. "Show all controls" returns to the full page. The choice is saved in `view.json`. Both views use the same controls, the same plan and the same approval.

The five pages (`src/gitfurl/manual.py`):
1. **Choose your installer.** You need a chosen installer to go on.
2. **Prepare your build space.** The prefix and runtime checks must pass to go on. The page explains that a prefix is a separate set of Windows files and settings, not a security sandbox.
3. **Choose your pieces.** Only the choices the route can honour can be changed. Interactive Setup stays available for scripts gitfurl cannot control.
4. **Review your instructions.** Only this page offers Run, and Run still opens the normal approval.
5. **Start building.** Progress, the result and the logs. Stop stays available.

Rules:
- Next never runs an installer. Changed inputs make the old plan invalid.
- Wide windows (at least 1040 px of workspace, `pamphlet.MIN_SPREAD`) show a two-page spread: illustration and instruction on the left, the live controls on the right, with a fixed centre fold. Narrower windows show one page.
- To turn a page, drag the lower right corner left, or the lower left corner right. Releasing past 45 % of the page width turns it (`page_turn.DRAG_THRESHOLD`); otherwise it springs back. Dragging, keys and buttons use the same checks, and no gesture approves or starts a run.
- The turning page is drawn with Tk shapes, not screenshots of controls. Animations use Tk's `after()`. Reduced motion skips them. Nothing delays Stop or hides a warning.

## First-run guide
- On first start, a short guide opens: language, what gitfurl is for, the build space, the installer, the pieces and the review (`tutorial.PAGES`). Help > Getting started / Language opens it again.
- Languages: English, Español, Русский. Finish or Skip saves the language and that the guide was seen. Closing the window saves nothing.
- The guide never runs an installer and never downloads anything. It translates the guide only, not the whole window.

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
- Browsers may show SVG text in another installed font, even when the SVG bytes match.
- The GitHub social-preview setting is separate from the tracked PNG and must be changed by hand.
- Screenshots come from the real app with synthetic data and no private paths. Label mock-ups as mock-ups.

## Accessibility
- Keep keyboard navigation, visible focus, contrast, reduced motion, text scaling, resizing and wrapping.
- Check Spanish and Russian text length in the guide.
- Tk does not expose widgets to screen readers. Do not claim screen-reader support or tests on a physical desktop that were not run.
- Avoid clutter, icon-only controls for important actions, fake progress and unexplained jargon.

## Checks for a release candidate
- Run Ruff and pytest with the versions CI pins. Run the window tests under Xvfb. Then look at real desktop layouts at 900 x 620 and 1300 x 860, at every text size.
- Check keyboard navigation, reduced motion, the guide in all three languages, the guided pages, the run approval, Stop, and the final status and log. Use synthetic fixtures, not a real installer.
- Run `nix flake check` and `nix build .#gitfurl`, and note the architecture.
- Run the release workflow as a build-only dry run (see [development.md](development.md#release-build-dry-run)). On a fresh configuration, check that the built program opens the language picker. The workflow's own window check only shows that the process stays up for 6 seconds under Xvfb.
- Compare the tracked artwork with the generator output, and look at the README animation and its reduced-motion picture.
