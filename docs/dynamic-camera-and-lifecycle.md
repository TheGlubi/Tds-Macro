# Dynamic Cataclysm camera and passive lifecycle

[Measured validation on five real Cataclysm views](cataclysm-camera-validation.md) · [Lifecycle planner and ordered capture preset](lifecycle-planner.md)

## Register placements in a different view

1. In **Calibration → Evidence session**, choose **Camera views**. Keep English, 2560 × 1440 fullscreen and 100% Windows and game UI scaling. Hide personal overlays. Arm the shortcut, then use it in the focused Roblox Player to capture the intended reference view and three changed views. Include a modest rotation, zoom and a view that changes the relative alignment of raised terrain. Return to the starting view for the final capture.
2. In **Calibration → Dynamic Cataclysm camera**, open the first `client.png` with its adjacent `capture.json`. Choose **Surface 1**, then click the corners of a convex region on a single physical plane. Pick a textured piece of terrain with stable corners. Include the placement area and surrounding features. Click **Finish surface**. Mark each additional elevation on a separate surface. Split sloped terrain where its slope changes.
3. Choose a named Teehee tower and click its intended point inside exactly one surface. Save the calibration. Use **Check another capture** for each changed view. Accepted points appear over the current view. The status shows the number withheld and gives the fit diagnostics. Check the landed points visually. Use **Back to reference** to edit marks. The original reference PNG is needed only to reopen the marks in their original view. The app saves feature descriptors and coordinates locally.
4. Start the Game Monitor again after saving. A saved dynamic reference takes precedence over the earlier fixed reference. The dry run gets only the projections supported by the current frame. A projected coordinate still needs independent placement legality or tower-instance evidence.

The registration uses SIFT landmarks, mutual descriptor matching and a robust homography per surface. Each fit checks inlier count, spread, competing transforms, forward and reverse error, orientation and scale. Placements need local inlier support inside the matched surface. Separate projections handle parallax between marked elevations. Steep or curved surfaces, occlusions, repetitive textures and extreme viewpoints can cause the reader to withhold points. No depth map or hidden world coordinates are inferred.

The five existing full-client Operator captures contain two nearby framings. An exploratory replay registered several stable structures across those framings. With three annotated surfaces and seven diagnostic points, the same-framing comparison projected seven points. The three shifted frames projected four, three and three points, withholding the rest. These are detector outputs, with visual inspection of the projected locations. They are not labeled placement ground truth. The map name and deliberate angle/zoom changes were absent from those captures. The separate Cataclysm validation report measures subsequent real captures against manually marked points. A regression exercises independently warped surfaces, off-support targets and a blank frame.

## Lifecycle recognition readiness

The passive lifecycle reports the next proposed flow step. It requires consistent observations across two frames, rejects unexpected or ambiguous screens, and accepts explicit disconnect and missing-window evidence separately. A vanished previously verified Player window can be an exit, a crash or a restart. The app does not launch or close a process. It resets the session when that window disappears or is replaced. It does not infer match completion from a missing window or a HUD change.

| Stage | Evidence still needed |
| --- | --- |
| Launch and join | Supported Player startup or join screen and first TDS lobby. Include a known disconnect dialog and, if one occurs, a crashed or closed Player followed by a successful relaunch. |
| Ordinary map choice and VIP fallback | Ordinary map menu, visible Cataclysm entry and confirmation, a complete ordinary list where Cataclysm is positively absent, and VIP entry and confirmation. An unreadable entry leaves VIP fallback unverified. |
| Setup | Visible exact five-tower loadout, Solo Fallen vote, 2× state, each approved modifier's exact name and selected state, and positive evidence of excluded Limitation Makes Creativity. The five approved official names still need review before setup can be marked verified. |
| Loading and first playable frame | Distinct loading, ready, and in-match references, including a short load. A visible wave alone does not attest to the setup or match state. |
| Strategy | Dynamic camera views, named empty and occupied points, selection of two towers of the same type, loadout prices, legality samples, upgrade paths and next levels. Collect Commander and DJ readiness, activation and cooldown, and the skip conditions described in the strategy checklist. |
| Victory/defeat and repeat | Both result variants, their reward labels and reward values, Play Again, and the next manual match transition. Arbitrary reward OCR remains unbound. |

Local reviewed templates can be developed with **Calibration → Save draft** and bound with two landmarks and observation templates, then saved in the application data folder under `calibration/tds-lifecycle/<bundle>/calibration.json` with its adjacent `reference.png`. Each bundle covers one compatible screen or layout. Add a top-level `lifecycle` object. This example uses illustrative marker names:

```json
{
  "states": {"MapSelection": ["map-title", "map-menu-frame"]},
  "fields": {
    "MapSelection": {
      "ordinary_cataclysm": [{"value": true, "templates": ["cataclysm-row"]}]
    }
  },
  "buttons": {"MapSelection": {"cataclysm": ["cataclysm-row"]}}
}
```

Use full-client templates verified from real observations. The supported state names are `ClientReady`, `Joining`, `Lobby`, `MapSelection`, `VipSelection`, `ModeAndModifiers`, `Loading`, `MatchReady`, `InMatch`, `Results` and `Reconnecting`. A bundled recognizer covers the stationary Ready prompt. The remaining real screens need local templates. The expected Cataclysm recipe and five unnamed guide references remain in the Teehee profile. Live launch, navigation, voting, gameplay, repeating and automated recovery remain disabled under the original rules review.

## One planned capture session

Use **Calibration → Evidence session** and choose **Ctrl+Shift+F9**, **F10**, **F11**, or **F12** with Ctrl+Shift. The shortcut is registered only while armed. Enter the labels in play order. Each press saves one labeled PNG/JSON pair while Roblox is focused, then advances to the next label. A focus or capture error leaves the same label pending. The plan presets are editable. Close the dialog to hide it while playing, or reopen it to see the next pending label and stop.

Combine join/setup, camera views, first placements, ability/path transitions and the result in one manually played match. Capture the alternate outcome in the next match where it occurs and a disconnect if one happens. For faster transitions, the existing delayed burst remains available. [Placement, ability and result checklist](strategy-dry-run.md#collect-remaining-evidence-with-one-planned-match)

When finished, review the full client frames for personal information. **Export split ZIPs** writes separate local archives under 30 MiB. Every capture and its metadata stay together. Extract all parts into the same folder. This works without a network upload.
