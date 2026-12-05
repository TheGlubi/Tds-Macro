# Passive Operator inspector

Open an original TDS client PNG with **Calibration → Load image** and then select **Inspect Operator panel**. The inspector opens the adjacent `capture.json` by default. You can choose the metadata and the optional viewport annotation in the dialog. **Show regions in preview** draws reading boxes inside the app. Each field reports its value or Unknown, its source rectangle, the detector, and similarity or the reason recognition was withheld.

The supported viewport for this reader is a 2560 × 1440 client at 96 DPI, fullscreen, English, and UI scale 100%. The original captures declare windowed. The separate [viewport annotation](../tdsmacro/operator_assets/viewport-correction.json) records the fullscreen correction reported in the handoff and scopes it to the five supplied PNGs. There is no automatic inference from monitor bounds. For future captures, the capture form remembers your last confirmed mode, language and scale.

## Reproduce the original checks

Extract the supplied archive locally and leave the original PNG and JSON files together. In PowerShell, run from the extracted application bundle using its own Python:

```powershell
.\python\python.exe -m tdsmacro.operator "C:\path\tds capture\03-level-0\client.png"
```

Run the same command for each image, or use the Calibration inspector. `--metadata` selects another manifest. `--uncorrected` verifies that the raw windowed mode is rejected. An incompatible viewport returns exit status 1 and a structured rejection. A compatible image can still contain unknown fields.

| Original folder | Selected panel | Displayed level | Cash | Upgrade quote | Card appearance | Cash covers quote |
| --- | --- | ---: | ---: | ---: | --- | --- |
| `01-empty` | Unknown | Unknown | 720 | Unknown | Unknown | Unknown |
| `02-preview` | Unknown | Unknown | 720 | Unknown | Unknown | Unknown |
| `03-level-0` | Operator | 0 | 420 | 325 | Enabled | Yes |
| `04-level-1` | Operator | 1 | 95 | 700 | Disabled | No |
| `o5-level-2` | Operator | 2 | 578 | 1,250 | Disabled | No |

For the original-image test suite, set `TDS_OPERATOR_FIXTURES` to the directory containing those five folders.

```powershell
$env:TDS_OPERATOR_FIXTURES = "C:\path\tds capture"
.\python\python.exe -m unittest discover -s tests -v
```

The five originals stay local and are omitted from the repository and ZIP. Without a fixture directory, the original-image tests are marked skipped. If a directory is explicitly configured and incomplete, the test suite reports the missing inputs.

## Recognition limits

The detector uses fixed client-relative regions for the title, panel marker, Level label, cash icon, and the separate numeric and card fields. The shipped masks are derived from the five seed captures and contain only binary glyph and anchor shapes. The level alphabet is 0–2. The cash alphabet is dollar sign and digits 0, 2, 4, 5, 7, 8, 9. The quote alphabet is dollar sign, comma, and digits 0, 1, 2, 3, 5, 7. Other glyphs need reference evidence for that field. Cash and level use light glyphs. Quote matching uses the observed green and red appearances. Clipped regions, abnormal spacing, invalid punctuation, unmatched outlines and ambiguous glyphs give Unknown. Similarity describes pixel agreement.

The level-2 panel's separate Cost row shows 1,325, while the next upgrade quote shows 1,250. The arithmetic affordability result uses the cash HUD and next-upgrade quote and is separate from card appearance. Panel identity does not imply a verified strategy tower, a placement result, a legal preview or an in-match state. The terrain framing changes between the first two and last three captures. The capture timestamps and views support static examples only. These seed fixtures do not establish general recognition accuracy.

The inspector never dispatches. There is no validated game adapter, actual game transaction or live-readiness conclusion from these images. The original rules-review gate remains in force.

## Verified build

Tested source `3e990578996b5433a12b320106c1b5203f86cb78`, from reviewed baseline `d347184`. The Windows ZIP in build commit `9606f8929019de752d52999c545dffc5acc1319b` contains byte-identical application code, glyph masks, scripts and tests from the tested source. Its SHA-256 is `5baddc6cb2d3e1886225133e26602b35af21cc31a5568e96d37eaf7984645777`.

All 60 automated tests passed on Linux from source and again against the extracted package using Linux Python. The five original images matched the table, and separate synthetic cases covered clipping, occlusion, unsupported glyphs, incompatible viewport settings and new digit combinations. The original-image group verified zero dispatch. The native Linux Calibration dialog read the level-0 original and displayed optional diagnostic regions. The existing native editor and recorder smoke also passed.

A run without the optional originals explicitly skipped the real-image group. No Windows execution of this build, Windows endurance, or live-game attempts were performed.
