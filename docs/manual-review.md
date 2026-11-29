# Manual redesign validation

The Workshop redesign is integrated on main through [#116](https://github.com/undecuple/gitfurl/pull/116).
That PR brought the earlier installer improvements and the full UI stack together.
The [main CI run](https://github.com/undecuple/gitfurl/actions/runs/46208801443)
passed the Python 3.11, Python 3.12, native, and secret-check jobs;
[CodeQL](https://github.com/undecuple/gitfurl/actions/runs/46208801444) passed.
Those checks do not verify particular Windows installers, physical-desktop
accessibility or the packaged application.

## Checks for a release candidate

- Run the pinned lint and source test suite. Run GUI tests under Xvfb, then
  inspect real desktop layouts at 900×620 and 1300×860 and every text scale.
- Verify keyboard navigation, reduced motion, scrollable onboarding in English,
  Spanish and Russian, active overrides, explicit run approval, Stop, and the
  final status and log. Use synthetic fixtures, not a real installer.
- Run `nix flake check` and `nix build .#gitfurl`, and note the architecture.
- Run the existing artifact-only release build for the candidate. On a fresh
  configuration, check that the packaged app opens the onboarding language picker.
  The current window smoke check only verifies process survival under Xvfb.
- Compare the committed assets with the generator output. Check the rendered
  README animation and reduced-motion fallback. Verify GitHub's live social
  preview separately from the tracked PNG.
- Replace older screenshots only with captures from the validated UI using
  synthetic data. Full-window localization remains out of scope.
