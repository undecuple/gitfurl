# Manual redesign review and validation

The manual redesign is a stack of draft changes; do not treat it as released or
merge-ready. The earlier installer behavior PRs overlap with gui.py and view
preferences and should be reconciled before integrating the manual stack.

## Review order

1. #104 — theme and design system.
2. #105 — onboarding and translation catalogs.
3. #106 — guided installation pages.
4. #107 — paper turns.
5. #108 — measured progress and outcomes.
6. #109 — advanced overrides and view preference.
7. #110 — shared isometric model.
8. #111 — README and SVG artwork.
9. Layout and validation — fixed navigation, scrolling guide and window tests.

The repository uses squash merges; after each approved parent lands, bring
the updated main into the next branch or prepare a fresh branch containing
only its unique commits, resolve overlaps, verify the diff, and retarget to
main. Do not force-push or assume a stacked PR has passed main-targeted CI.
Keep original branches until their changes have been reviewed.

## Required checks on the integrated source

```sh
nix shell nixpkgs#uv -c uvx --from ruff==0.11.13 ruff check .
nix develop -c env PYTHONPATH=src python -m pytest -q
nix flake check
nix build .#gitfurl
```

Verify pytest 8.3.5 is used for CI parity. Run graphical tests with Xvfb
installed, then manually inspect a physical desktop at 900x620 and 1300x860,
all supported text sizes, English, Spanish and Russian, and reduced motion.
Review keyboard navigation, page transitions, dialog focus, small-screen
wrapping, active override visibility, run approval, Stop, logs, and failure
results. Use synthetic installers only; do not start Wine or a real installer
for a presentation test. Verify asset regeneration and inspect the README
and social preview on a narrow viewport.

Existing screenshot and icon assets still show the prior design. Capture
new screenshots with synthetic data only after the integrated UI passes.
Full main-window localization, physical-desktop accessibility, release artwork,
new application icons and the actual GitHub social-preview setting remain
follow-up work. No integration or CI success is claimed by this document.
