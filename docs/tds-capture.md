# Passive TDS capture and binding checklist

Live dispatch remains disabled. This workflow saves one user-requested frame and never sends game input. Manually open Tower Defense Simulator in the Windows desktop Roblox Player. Keep the full client visible on a single monitor. Use **Calibration → Capture game frame**, choose an evidence label, enter the observed window mode, language and UI scale, and switch to the intended game screen during the five-second delay. The saved folder contains `client.png` and `capture.json` with physical client bounds, effective DPI, monitor geometry and your declared UI settings. Open the PNG in Calibration to inspect regions in the app. Capture only gameplay and menus with chat and personal information out of view.

From an extracted ZIP, use the bundled interpreter for scripted inspection:

```powershell
.\python\python.exe -m tdsmacro.game_capture --output "$env:LOCALAPPDATA\TDS Macro\capture-evidence" --sample upgrade-quote --mode windowed --language en --ui-scale 100
```

Add `--binding path\calibration.json` to report matching landmark-gated regions in the manifest. Keep a separate reference set for each verified viewport and UI configuration. The recorder checks that the same Roblox Player remains in the foreground around the screenshot. Its occlusion sampling is a guard and still requires visually unobstructed evidence. The app does not launch or activate the game.

For the next milestone, use the [single-match collection order](strategy-dry-run.md#collect-remaining-evidence-with-one-planned-match). **Capture game frame** can save a short burst. The CLI accepts `--frames 4` or `--frames 8`. Use fullscreen when that is the observed mode.

## Required images and what they block

| Capture | Missing behavior it blocks |
| --- | --- |
| Normal lobby and map list, with Cataclysm present and absent | Verify the launch state and choose the ordinary Cataclysm entry before VIP. |
| VIP map screen, with Cataclysm available and temporarily unavailable | Bind the positive VIP path and safe retry. |
| Setup showing Solo Fallen, 2×, the exact five equipped towers, and each selected modifier | Verify the approved match settings. |
| Crossed-out-eye modifier with its visible name and selection indicator | Bind modifier 1. |
| Green medical-plus modifier with its visible name and selection indicator | Bind modifier 2. |
| Bomb-face modifier with its visible name and selection indicator | Bind modifier 3. |
| White-wing modifier with its visible name and selection indicator | Bind modifier 4. |
| Red figure/padlock modifier with its visible name and selection indicator | Bind modifier 5 and verify Limitation Makes Creativity is absent. |
| Loading, first match HUD, and stable Cataclysm camera landmarks before/after changes | Distinguish short loading from ready and verify the camera before clicking. |
| Idle loadout and hover price for Operator, Shotgunner, Commander, DJ Booth, and Juggernaut | Positively identify the control for the requested tower and its price. |
| Armed previews for each tower, with legal and illegal placement at the same named location | Identify placement mode, the armed tower, and legality at the intended point. |
| The positively empty slot before placement, the same slot with a correctly identified Operator at displayed level 0, and a wrong tower or a rejected placement | Bind absence separately from a base tower and reject incorrect placement confirmation. |
| Matching Operator panel immediately after placement, after its first upgrade, and after its second upgrade | Bind displayed levels 0, 1 and 2 with no offset. |
| Intended and wrong selected panels with readable identities and current levels | Bind selection and prevent upgrades to a similarly positioned tower. |
| Next upgrade price, quoted level and available path selections | Bind the verified quote and upgrade path before purchase. |
| Matching successful upgrade, failed upgrade, and observed maximum level | Confirm the resulting level/path and symbolic maximum. |
| DJ display on Green and Red while another tower is selected, plus before/after effects | Distinguish an already-active track and verify Green/Red activation. |
| Commander availability, visible Caravan price and successful effects/cooldowns | Bind affordable Caravan execution and Call to Arms rotation. |
| Whole-wave enemy-count evidence and labeled Fallen Guardian HP at and above 15,000 | Verify optional skips and calibrate the HP rounding threshold. |
| Win, loss, recognized disconnect, and ambiguous or unsupported game screens | Verify replay, fresh-match recovery and no-input unknown stopping. |

The reusable tower workflow requires a positively observed empty placement, a matching loadout slot, and a price. It checks armed preview identity, moves the pointer under the same dispatch policy when a preview is required, checks legality at the target, and waits for the correct tower in the resulting image. A selected tower must match both the calibrated point and the panel identity. An upgrade requires the verified next level, a path when requested, a fresh price, and the resulting level/path. Imported calibration always remains passive. The optional `runtime.tower_workflow` object maps `loadout` tower names and `paths` path names to existing semantic controls. An adapter still needs real detectors to supply the required readings and a permitted dispatcher.

### Slot observation contract

For each placement, the decoder emits `tower_present_<slot>` from positive empty or occupied evidence. An empty slot has `false` and no tower type or level. An occupied slot has `true`, a positively identified `tower_type_<slot>`, and the exact displayed integer in `tower_<slot>` including 0. Missing or contradictory evidence is unknown. A different identified tower counts as occupied and cannot satisfy the intended tower condition. A selected panel also needs a matching slot, `selected_type`, and displayed `level`. Bind detectors for these fields from distinct empty, occupied, wrong-tower and occluded examples before relying on them.

## Guide details still unresolved

- First three Operators’ placement and upgrade interleaving. Blocks their exact build ordering.
- Order of the eleven remaining front Operator points and the other unnumbered placements. Blocks mapping symbolic tower IDs to their exact positions.
- Exact eligibility within the broad wave phases. Blocks final per-action wave bounds.
- Which Shotgunners stop at level 3 or advance to 4, and whether the upgrades interleave. Blocks final Shotgunner actions.
- Juggernaut top-path selection step and each observed maximum level. Blocks binding the exact final upgrades.
- The optional Purple intervention trigger, the condition for returning to Red, and any wave-32 cooldown reservation. Blocks the Purple and return rules.
- Commander rotation spacing, eligible Commander levels, Caravan prices, and track-specific DJ effect/cooldown evidence. Blocks real ability timing.

The approved transcription remains the starting point. The source guide, demonstration, and official rules are separately tracked in [the rules review](rules-review.md). Never infer permission or readiness from mock or passive results.
