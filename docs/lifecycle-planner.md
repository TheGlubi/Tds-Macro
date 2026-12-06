# Passive match planner

The Game Monitor evaluates Roblox startup, join, lobby, map selection, setup, loading, Ready, in-match play, results, repeat and recovery. All actions are proposals. The monitor has no live launch or dispatch path.

- A missing supported Player window can produce a launch proposal. The monitor distinguishes a visible window in another app's background from window loss. Window loss clears match evidence and can reflect an exit, a crash or a restart.
- A recognized join control leads to TDS. Ordinary map selection is first. VIP requires explicit evidence that Cataclysm is unavailable in the complete ordinary list. An unreadable entry supplies no fallback.
- Setup checks Cataclysm, the exact loadout, Solo, Fallen, five approved modifiers, exclusion of Limitation Makes Creativity, and 2×. Check 2× on the screen where it appears. Individual modifier changes require a readable row state and verified control. To verify the whole modifier set, supply an exact selected list or five per-row states plus a selected-count reading of five.
- Screen transitions and controls require two consecutive fresh observations. A fast load can omit a separate loading frame when the next state is positively recognized. Prolonged loading prompts inspection. It does not authorize a blind retry. A focus gap clears preparation and camera evidence.
- Victory and defeat are tracked separately. A contradictory result blocks Play Again. A known result and its visible Play Again control may support a proposal while reward remains unknown. Leaving results clears preparation for the next match. A recognized disconnect with a visible rejoin control can propose rejoining.

The real Cataclysm screenshots establish the stationary **Ready? / 0/1 Required / READY** panel with the pre-wave counter. The reader recognized all five provided Cataclysm views offline. A Ready reading establishes neither map selection nor the configured mode. The older Operator fixtures provide stationary positives, a fading prompt and an in-match negative. All remaining real screen bindings still need examples. The offline tests exercise full-client synthetic pixel templates through the same decoder and state machine.

## Repeatable camera initialization

1. After loading, identify the spawn or current camera stage using permanently visible landmarks. Different spawn locations and heading variants need their own reference observations. If the build camera is already within registration tolerance, verify it directly.
2. Use a calibrated overview zoom as a repeatable starting point. Then center a permanent landmark in the reference framing. Identify a second, well-separated landmark to resolve heading. End at the calibrated build zoom and verify it. Each step proposes a symbolic action only when that stage and its control are recognized. The sequence waits for visible evidence of the next stage. Camera gestures and counts still need real calibration.
3. The existing dynamic registration verifies the build view, including the first strategy slot and at least two other well-spaced marks. The planner currently allows up to 24 client pixels of residual displacement from the reference and requires two fresh accepted views within 4 pixels of each other. These are initial acceptance tolerances to check on real fresh matches. Camera recognition cannot verify tower occupancy or legality.

The camera captures already supplied tested registration near the restored view. They did not record the fresh-spawn-to-build sequence or confirm a universal starting camera. Keep the previous fixed reference if you use it for comparison. The repeatable initialization planner is intended to use the dynamic reference.

## Collect the lifecycle screens in one ordinary match

Open **Calibration → Evidence session** and choose **Lifecycle · ordinary**. If the ordinary list has no Cataclysm, use **Lifecycle · VIP fallback**. Edit or reorder the labels for the controls you encounter. The capture shortcut saves the pending label and advances. Hold **Alt** with that same shortcut to skip a label you missed or a screen that never appeared. For example, with **Ctrl+Shift+F9**, use **Ctrl+Alt+Shift+F9** to skip. Capture only the Roblox desktop client with personal overlays hidden.

| During this part of the match | Capture |
| --- | --- |
| Start | The first usable Roblox Player view or visible TDS entry, the joining screen if visible, and the TDS lobby. Skip client entry if Roblox opens directly into TDS. The browser and launcher are outside this capture tool. |
| Choose the map | Complete ordinary list, the Cataclysm entry or confirmed absence, VIP entry only if used, and visible Cataclysm confirmation. |
| Configure | Exact loadout, Solo state, Fallen vote, each of the five modifier rows before and after selection with its full official name visible, and the final selected set showing the excluded modifier off. Capture 1× and 2× where the speed control appears. |
| Load and align | Loading if it remains visible, the untouched spawn view, overview zoom, centered landmark, corrected heading, build reference and the Ready screen. Capture the first active view after the match starts. |
| Finish | The outcome and reward together, the Play Again control, and the next screen after choosing it. |

A normal match produces a single outcome and may never disconnect. Capture the alternate result when it occurs naturally, and use **Lifecycle · recovery** if a disconnect is available. One image per state is sufficient to start a template. Two separate captures of a stable screen let the replay demonstrate its transition. Full captures stay local and the existing split export keeps pairs together.

To inspect a folder containing the numbered capture pairs with optional local templates:

```powershell
.\python\python.exe -m tdsmacro.lifecycle_replay "C:\private\session" --calibration "C:\private\tds-lifecycle"
```

Omit `--calibration` to check the bundled Ready recognizer alone. The report distinguishes single-frame recognition from two-frame confirmation. Individual capture labels are for your review. They supply no state or setup facts.

Reviewed templates use the existing [lifecycle binding format](dynamic-camera-and-lifecycle.md#lifecycle-recognition-readiness). Before binding modifiers, put `approved-modifiers.json` alongside the template bundle folders under `calibration/tds-lifecycle`. Use each exact `setup.modifier_references` description in [the Teehee profile](../tdsmacro/profiles/teehee-v1-commander.json) as a key, with its reviewed in-game name as the value. Bind `modifier_1` through `modifier_5` in that order with explicit true/false appearance templates. Bind `camera_stage` to `spawn`, `overview`, `centered`, `oriented`, or `build` where visible and pair it with separately verified camera-control evidence. No launch, camera or gameplay input is available.
