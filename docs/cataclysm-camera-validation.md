# Cataclysm camera validation

The five Windows 11 captures from 6 December 2026 use the supported 2560 × 1440 viewport. Capture **001** provided the reference. I marked corresponding points by eye using zoomed image crops with pixel grids and used their full-client pixel coordinates. Target annotations were never passed into the feature matcher. The ten test marks cover four regions: two potential ground placement areas on opposite sides of the scene, a raised bunker ledge, and the elevated roof. The raised structures are geometric checks. They do not establish where towers can legally be placed. Three marks were occluded or had no clear counterpart in capture 004.

The error is the Euclidean distance from the emitted projection to the manual mark. A withheld point has no measurable projection error. Manual labels carry a few pixels of uncertainty on soft terrain boundaries.

| Capture | Scene change | Scored / visible marks | Mean error | Maximum error | Coverage |
|---|---|---:|---:|---:|---|
| 001 | Reference | 7 / 10 | 0 px | 0 px | Reference sanity check. Three marks lacked local support. |
| 002 | Rotation | 3 / 10 | 2.28 px | 5.07 px | Both ground areas. Roof had 8 inliers, and the ledge marks lacked local support or a corroborating patch. |
| 003 | Zoom out and rotation | 1 / 10 | 1.49 px | 1.49 px | West ground only. The roof and ledge had too few consistent matches, and the east marks fell outside support. |
| 004 | Steep perspective | 0 / 7 | — | — | Rejected. The roof had 8 candidate matches and the ledge had 1. West and east terrain each had 7 inliers, below the minimum of 12. The ledge is also partly hidden. |
| 005 | Approximate restoration | 6 / 10 | 0.95 px | 1.96 px | Both ground areas and two roof marks. |

## Observed range

The roof eave moved by roughly 19° in the image in captures 002 and 003. Its visible span was about 95% of the reference length in 002 and 59% in 003. These are image measurements, not physical camera angles or global zoom limits. Moderate rotation worked at some ground locations, and the large zoom-out retained one validated point. The steep view is outside the verified range, and coverage varies by surface. The approximate restoration passed despite small shifts in the terrain and building edges.

The baseline at `3ae0e1c` emitted a ground-area point in capture 002 that was about 13 px from its manual mark. The revised reader withheld it because local terrain did not corroborate the projection. The remaining 002 error max is about 5 px. The revised reader balances landmarks over image tiles, de-duplicates repeated SIFT orientations, tests robust perspective fits and uses a simpler affine fit when its residual is already small. It rejects extreme local foreshortening, avoids extrapolation outside the inlier hull and checks new marks against a local terrain patch before it accepts textured projections. Any patch-based correction is bounded. Older dynamic calibrations load without mark patches. Open their original reference and resave to include the new check.

## Reproduce locally

The [manual annotation file](cataclysm-camera-annotations.json) contains coordinates and surface outlines only. Keep the five original screenshots and their adjacent manifests in private storage. From the extracted Windows bundle, run:

```powershell
.\python\python.exe scripts/check-camera-registration.py "C:\private\tds"
```

The report lists every emitted or withheld mark, its reason, candidate and inlier counts, and the per-view error summary. To inspect the UI, open a reference in **Calibration → Dynamic Cataclysm camera**, mark surfaces and placements, and choose **Check another capture**. Select a tower from the list to see its rejection reason when a projection is withheld.

These five captures are sufficient for the measured range. Wider coverage under steep views is a separate target. It would need an additional reference that shows permanent terrain near the desired slots from an intermediate tilt. Live dispatch remains disabled.
