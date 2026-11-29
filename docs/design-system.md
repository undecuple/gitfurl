# Gitfurl design system

## Direction
Gitfurl should feel like a professional interactive brick-building instruction book:
warm, calm, approachable and precise. Use original brick-inspired artwork, not
official LEGO artwork or an implication of affiliation. Clarity, accessibility and
installation safety take precedence over decoration.

## Palette

The approved pamphlet redesign uses the saturated Workshop palette in actual
controls, not only artwork. Primary actions and the current numbered step use
yellow (#FACC30), with charcoal labels and a visible boundary. Hover uses
#FFE06B. Selected options use pale blue (#E4F2F6) with dark blue (#00678F)
text and outline; the active navigation marker uses #158FC2. Keep existing
warning, success and error roles separate. The existing brick-built g icon
retains its original colours. Do not substitute artwork colours for status.

Prefer installed Exo 2 for headings and Open Sans for body and controls,
followed by Noto Sans, Roboto and readable system fallbacks. The application packages original Exo 2, Open Sans and Press Start 2P
files with their upstream OFL notices and registers them process-locally on
Linux before Tk starts. Use Press Start 2P only for numbered brick markers,
not paragraphs or critical instructions. Noto Sans and Roboto are installed
fallbacks. Never download or install fonts system-wide at runtime. Verify
font resolution and variable-font weights on the actual release bundle.


| Role | Colour |
|---|---|
| Application shell | #222B29 |
| Secondary surface | #303C37 |
| Primary action | #FACC30 |
| Completed step | #A4D7C2 |
| Text on dark surfaces | #FAF2E5 |
| Errors and warnings | #F3A49A |
| Instruction paper | #F5EBD9 |
| Paper text | #37483F |
| Secondary paper text | #646C60 |
| Paper border | #D6CBB8 |
| Active step | #FACC30 |

Use shared tokens in theme.py. Supporting dark borders, hover and disabled fills
are implementation colours. Charcoal labels on yellow primary buttons are
mandatory for contrast. Normal text must reach 4.5:1 and meaningful non-text
indicators 3:1. Paper borders are decorative; do not rely solely on colour.

## Typography, layout and controls
Use a readable system sans-serif with Cyrillic support; monospace for raw logs.
Reserve block lettering for the wordmark. Keep named-font scaling and the shared
4/8/12/16/24 px spacing scale. Use the 9/10/12/22 pt caption/body/lead/title
scale as a starting point. Wrap prose, allow scrolling, and avoid fixed widths
that truncate translations. Keep primary actions visible at the minimum size.
Use restrained square beveled brick buttons, small raised studs, explicit labels,
keyboard-operable controls, visible focus, and reasons for disabled actions.
Use original isometric illustrations with consistent perspective, upper-left
lighting, playful accent colours and simple silhouettes. Artwork supplements text.

## Instruction pages
The target workflow is a cream instruction sheet inside the dark shell. Each page
has a step number, heading, short explanation, relevant controls and stable
Previous/Next actions.

1. Choose your installer: explain user-supplied files; detect format and archives.
2. Prepare your build space: show destination and defaults; explain a Wine prefix
   as separate Windows files and settings, not a security sandbox.
3. Choose your pieces: show only options the chosen route can honour. Preserve
   interactive Setup for custom scripts that cannot be controlled.
4. Review your instructions: show route, destination, tasks, network limitations
   and warnings. Explicit approval remains mandatory.
5. Start building: measured progress, logs, cancellation and current phase.
6. Completion or failure: recovery or folder-opening actions. A successful exit
   is not proof the installed program works.

Preserve selections; validate prerequisites; invalidate stale plans when inputs
change. Next must never execute an installer. Compact and advanced interfaces
must use the same planning and approval logic.

## Motion
Guided pages use a two-leaf spread at widths that leave sufficient room for
the real installer controls: illustration and instruction on the left, controls
on the right, a stationary shaded central gutter, and fixed action bars.
At narrow widths use a readable single-page layout rather than clipping controls.
The current split threshold is 1040 pixels of workspace. Compact mode remains
the original single-page controls.

Drag the lower right corner left to advance and the lower left corner right
to return. Release after 45% of the leaf width to commit, otherwise snap back.
The exact same navigation guards apply to dragging, keyboard and buttons;
no gesture may approve or start an installer. Rotate the paper leaf around
the fixed hinge in wide mode; draw the paper face and shaded curl with Tk
vectors, not screenshots of live controls. A drag does not change live
controls until navigation is validated. Schedule using Tk after(), not blocking
loops or sleep. Reduced motion skips decorative transitions. Never delay Stop
or obscure warnings. The current renderer approximates the leaf projection;
the printed mockup is the visual target, not a claim of physical paper simulation.

## First run and localization
Start with English, Español and Русский selection. Persist selected language and
tutorial dismissal locally. Reopen from Help. Explain the purpose, build spaces,
installer choice, optional tasks, approval, progress and results. Provide Back,
Next, Skip and Finish; never run installers or download anything in a tutorial.

Use centralized catalogs with stable keys, English fallback and UTF-8. Preserve
format placeholders and do not translate paths, arguments, internal IDs or raw
logs. Keep source catalogs reviewable, compare keys and placeholders when
updating translations, and test longer Spanish and Cyrillic strings. Clearly
distinguish translated onboarding from full application localization.

## Progress and errors
Use actual byte counts and measured throughput where available, elapsed time,
memory, phase and estimated ETA when supported. Indeterminate progress is
appropriate for Wine when no reliable total is available. Brick assembly must
not invent a percentage. Show plain-language failures, preserve diagnostic
details and offer explicit recovery actions. Never automatically retry, weaken
checks, modify system settings, or claim a prefix is isolation.

## Repository branding
Use the same palette and original brick motifs for README, banner, Project Facts,
social preview, application icon and release art. Project Facts should look like
an instruction sheet and retain accurate claims. Keep editable artwork and
reproducible asset scripts. Screenshots must come from the actual application
with synthetic data and no private paths; distinguish prototypes from screenshots.
Generating a social preview does not set the GitHub repository setting.

## Accessibility and acceptance
Maintain keyboard navigation and visible focus, sufficient contrast, reduced
motion, text scaling, resizing and wrapping. Test supported window sizes,
Spanish and Russian expansion, and GUI behavior under Xvfb. Do not claim
screen-reader or physical-desktop verification without testing. Preserve the CLI,
approval and safety checks. Prefer a numbered page with one clear primary action
and a restrained illustration; avoid saturated toy palettes, clutter, icon-only
critical controls, fake progress, and unexplained technical jargon.

This document specifies the intended direction. A palette change alone does not
implement the instruction-book workflow, onboarding, animations or new artwork.

## Consistency pass

The installer workspace (guided and all-controls modes) uses the cream sheet,
with lighter inset control cards. Library, settings, action bars and diagnostic
logs retain the dark shell. Dark semantic text counterparts are defined in
`theme.py` for success, warning and error messages on light surfaces. Use the
same `PillButton` controls and type scale in the tutorial and installer; numbered
stud markers communicate current, visited and upcoming pages without relying
on colour alone. On guided pages, Next is the primary action until Review;
only Review exposes Run, which still opens the existing explicit approval.
The running page keeps Stop available. A build space must satisfy the existing
prefix and runtime checklist before advancing. Installer choices that cannot
be honoured by the route are informational, not editable.

The application uses an abstract installer console, not a house: studded base,
side rails, runtime and option pieces, and a printed terminal brick. All parts
occupy integer stud pitches and plate-height layers, with full support below
each elevated part. Repository branding uses the same validated assembly model. Use shared projection, lighting and stud geometry; retain
the original brick-built g icon. Illustrations supplement, not replace, task
text or actual run measurements.

## Workshop palette and stages

| Decorative brick | Colour |
|---|---|
| tangerine | #F4A261 |
| sunshine | #F6CF57 |
| brick coral | #E77C73 |
| sky blue | #79ADD9 |
| brick mint | #83C5A5 |
| lavender | #B5A0D9 |

The original muted palette is retained for the unchanged icon and legacy control roles, not assembly illustrations.
Application diagrams use the saturated Workshop colours on a pale-blue stage.
The manual shows the baseplate, runtime supports, option pieces, review assembly
and terminal. Tutorial illustrations are instructional, not run status. Native
output fills actual model pieces, reserving the last piece and bright terminal
for a successful run; unknown progress stays indeterminate. Failed or cancelled
runs never show a completed assembly. Exploded placement diagrams and the
parts inventory are the next illustration stage.

## Deterministic art and Project Facts

All project artwork uses explicit Python/vector source and fixed layout data,
not diffusion, randomness or externally hosted art. The app, banner, social
cover and numbered Project Facts pamphlet share the same stud-grid assembly.
Verify generated SVG bytes and aliases with the canonical generator's
`--check` mode. Raster exports require pinned renderer versions and the
bundled upstream fonts; compare repeated exports before publishing. Preserve
the original icon and the factual safety statements. Browser text fallback
can affect rendering even when vector source bytes match.
