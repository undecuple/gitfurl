# Manual artwork

The shared isometric model is in `src/gitfurl/brick_art.py`. The application draws it using Tk Canvas; `tools/make_manual_assets.py` generates editable SVG artwork.

```sh
PYTHONPATH=src python tools/make_manual_assets.py
```

The README uses the animated manual banner and quick-guide facts graphic. The static social-preview SVG is a source asset: render it to PNG locally and inspect it before uploading it in GitHub settings. The settings have not been changed. Existing application icons, release artwork, and screenshots are intentionally retained pending graphical verification.

Review the rendered assets at README and mobile widths. Verify the final static state and reduced-motion behavior. The checked-in SVG files were produced from equivalent geometry and layout; byte-for-byte regeneration with the Python script remains to be verified.
