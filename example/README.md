# Sample files

These synthetic product photos work with the color assistant.

| File | Product | Product-color swatches typically extracted |
| --- | --- | --- |
| `coral-cup.png` | Injection-molded polypropylene cup | `#D0362B`, `#EE4C3A`, `#EB6B58` |
| `teal-crate.png` | HDPE storage crate | `#043B3C`, `#0C5A5C`, `#25787B` |
| `yellow-hard-hat.png` | ABS safety helmet | `#EEA806`, `#EFB748` |

## Try them in the assistant

1. Open <http://127.0.0.1:8000/> and drop `coral-cup.png` onto the message box.
2. Ask "Extract a palette from this image". The largest color area is often the background.
3. Choose the coral swatch nearest `#EE4C3A`, or open **Image viewer** and select a region.
4. Ask "Mix 5 kg" to estimate a digital recipe from the current inventory.

`material-palette.json` lists the default inventory, with its resin marked, and its 230 kg batch.

The listed colors are extraction examples rather than certified product measurements. Lighting, compression, and surface reflections naturally create several visible colors on one physical object. Production calibration should use controlled lighting or spectrophotometer readings.

## Sample API request

```bash
curl -X POST http://127.0.0.1:8000/api/extract \
  -F "file=@example/coral-cup.png" \
  -F "colors=5"
```

To analyze only the cup after inspecting the full-frame palette, include an
ROI in original-image pixel coordinates:

```bash
curl -X POST http://127.0.0.1:8000/api/extract \
  -F "file=@example/coral-cup.png" \
  -F "colors=5" \
  -F "roi_x=120" -F "roi_y=80" -F "roi_width=640" -F "roi_height=640"
```

The returned palette records `source` as `full_frame` or `roi` and preserves
the full-frame palette as context. A target must still be explicitly chosen
from a swatch, manually entered, or selected through the interface before a
formulation request is enabled.
