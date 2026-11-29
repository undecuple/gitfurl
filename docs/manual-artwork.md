# Manual artwork

The application and README use one interlocking installer-console model in
`src/gitfurl/brick_art.py`. All artwork is deterministic Python/vector source.
The layout data in `tools/manual_layouts.json` defines the banner, social cover
and the open Project Facts instruction pamphlet. The original brick-built g
icon is preserved.

```sh
PYTHONPATH=src python tools/make_manual_assets.py
PYTHONPATH=src python tools/make_manual_assets.py --check
PYTHONPATH=src python tools/make_manual_assets.py --social-png
```

The social PNG export requires resvg 0.50.0, with only the three bundled
upstream fonts loaded. The Linux x86-64 CI renderer is pinned by SHA-256;
two exports must agree byte-for-byte and match the tracked PNG. Browser SVG
text can fall back to installed fonts. The full `--png` export also requires ImageMagick and regenerates the
icon sizes and favicon. Use `--social-png` for a cover-only change to avoid
changing the existing icons. SVG aliases must be byte-identical.

Do not introduce random variation, diffusion-generated artwork, external
images, runtime downloads, machine-specific paths, or timestamps. Assembly
diagrams must represent exact prefixes of the same validated stud-grid
model. The banner's fixed animation sequence has a final-state reduced-motion
fallback. Project Facts is a numbered, two-leaf pamphlet, retaining every
safety statement. Review the rendered assets at README and thumbnail size.

The live GitHub social-preview setting is separate from the tracked PNG.
The tracked PNG must be regenerated before release; the previous PNG is
retained until a verified raster export is available. Replace old screenshots
only with actual, validated synthetic-data application captures.
