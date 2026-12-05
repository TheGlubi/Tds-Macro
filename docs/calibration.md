# Calibration and recorder

1. In **Calibration**, open the offline range and select **Capture range**, or import a local screenshot. The mock detector reports recognized state and any available wave, cash, tower selection and level.
2. Choose **Point** or **Region** and assign a name. Click a placement point or two corners of a region. Markers are drawn within the app preview.
3. Select **Compare current** to inspect the reference and a second capture side by side. The table shows per-region similarity and rejects mismatched viewport geometry.
4. Select **Save calibration draft**. The folder contains the untouched reference PNG, region template crops, and draft geometry in screenshot coordinates. Use **Open draft** to restore the saved markers. A draft does not grant execution permission or become a runtime detector automatically.

The mock requires an unobstructed 760 × 500 client capture. Initial landmarks, state cues, and per-control checks must match the bundled mock calibration. Linux tests use an X11 display. Windows has a per-monitor-DPI request and client-to-screen coordinate checks in its backend, pending validation on actual Windows display configurations.

To record, select the mock profile in **Strategies** and click **Record clicks**. Manually play the offline range and then open **Review recording**. The recorder stores up to 60 click events with before/after images rendered to the range. It classifies a placement, upgrade, selection, or targeting change only when the pixels establish the result. Add an interpretation to the editor, review its conditions and verifier, and remove its `review: required` field when ready. Unclassified clicks remain evidence and do not become raw playback actions.

A real calibration still requires unoccluded game screenshots, verified display and camera geometry, the selected guide and demo, exact modifier labels, real font samples, reliable target identity and game-state recognition. Record only the relevant regions and obtain per-view anchors and positive confirmation footage. Scope and permitted operation must be established before live inputs are implemented or exercised.

## Bind and check runtime data

Use **Bind saved draft** after saving the marked reference. Identify two distinct landmark regions, one or more named observation-template regions, and any semantic controls in `control=point` form. Record actual DPI, window mode, UI language and UI scale. The viewport dimensions come from the reference. A profile placement uses the name of a calibrated point.

Use **Check runtime calibration** with a separately captured image and its observed settings. The runtime checks image and viewport size, DPI, mode, language and scale, then requires all configured landmarks to match before reporting template evidence. It returns unknown for mismatch or a stale frame. A semantic adapter can assign positive combinations of templates to states, observations and controls and must resolve conflicting matches as unknown. Imported bindings remain passive.

Focused recording input is separate from replay. A future game event source must provide a stable foreground window identity, a focus epoch, trusted provenance for physical input, and evidence that no text entry surface is active. The recording layer saves a bounded pair of observed frames and converts supported changes into reviewed drafts. The mock uses its own window events for clicks and camera arrows. No native game recording is currently exposed.
