# DroneDream brand assets

[editions.json](editions.json) defines the five product names, edition labels,
three gradient colors, window surfaces and canonical icon hashes. The Windows
[title bar](../../apps/desktop/src/src/window_chrome.rs) uses the light surface.
The [workbench](../../apps/web/src/brand/) uses the same palette in TypeScript and CSS.
Use [the schema](editions.schema.json) when editing this file.

[icons](icons/) contains one transparent mark and one lockup per edition, plus
the separate approved website favicon. The [builder](../../tools/build-brand.py)
checks geometry and hashes, prepares Windows images and copies the favicon.
Keep the approved separator spacing and the large edition labels. The visible
fifth edition is DroneDream · AGENT. Its internal identifier is `autonomy`.

From the product repository root run the following commands as needed.

```bash
python tools/build-brand.py --web                # Update the workbench after palette changes
python tools/build-brand.py --check              # Verify icons and workbench output
python tools/build-brand.py --edition universal  # Generate the Windows assets and favicon
```

Branding only affects presentation. Hardware access is controlled separately.
