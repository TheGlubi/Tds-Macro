# Teehee passive strategy dry run

[Dynamic camera registration, lifecycle evidence and hotkey sessions](dynamic-camera-and-lifecycle.md)

Open **Game Monitor → Teehee dry run** and start monitoring on Windows, then return to Roblox and play manually. The dry run shows the next candidate from the bundled Teehee v1 Commander strategy, its wave window, conditions, dependencies, available evidence and reason for waiting. Recurring rules are evaluated in strategy priority order. The passive adapter has no input backend. Live dispatch remains disabled pending rules review.

The reader passes the observed wave, cash, panel type, displayed level and price into the strategy's observation model. The displayed price belongs to the selected panel. It becomes relevant to an individual strategy tower only after slot identity is independently verified. A saved point is a viewport coordinate. Occupancy, selection, legal placement, the next upgrade level and upgrade path each require their own positive evidence. An unknown or obstructed observation supplies none of those facts.

The current adapter can explain construction and recurring rules while the match and setup checks are outstanding. It cannot verify the starting setup, mark real strategy steps complete, or tell you that a specific action is ready based on this recording alone. The first construction candidate is the first front Operator in the transcription. Its exact opening order remains unresolved.

## Replay a recording locally

Extract both parts into the same folder so it contains each `sample-NNNN.png` beside its matching JSON. In **Teehee dry run**, choose **Open recording folder**. Use **Previous**, **Next**, **Go** or **Play** to review samples. Playback displays four recorded samples per second for review. The counter shows the elapsed capture time stored in the original recording. **View crops** opens the current sample locally with the portrait band redacted. The **Readings** tab shows that sample's recognized HUD and panel values.

The 192-sample recording spans 584.6 seconds. Offline replay recognized 181 wave values, 191 cash balances and 98 selected panel types. It confirmed zero strategy actions. The recording contains HUD and panel crops, so replay cannot verify camera landmarks or tower positions.

The extracted Windows package also provides a local command. Add `--frames` to include individual readings and strategy checks in the JSON output.

```powershell
.\python\python.exe -m tdsmacro.tds_replay "C:\private\game-monitor-evidence"
```

## Calibrate a fixed Cataclysm view

1. Manually align the Cataclysm camera as you intend to use it throughout the build. On the same monitor, use English, 2560 × 1440 fullscreen, 100% Windows scaling and 100% in-game UI scale. Take one **Calibration → Capture game frame** labeled **camera-anchor** with the observed display mode set to **fullscreen**.
2. Open **Calibration → Cataclysm camera and placements → Open reference capture**. Choose that capture's `client.png` with `capture.json` beside it.
3. Mark **Landmark A** and **Landmark B** by clicking two opposite corners for each. Choose separate 24–192 px rectangles around permanent terrain edges, clear of HUD, chat, enemies and animated effects. Use **Actual size** and the scrollbars when you need pixel precision.
4. Pick a named Teehee tower and click its intended placement on the reference. Mark only points you have verified against the guide. Save a partial set if useful. The editor shows progress out of 30 and saves the two small local landmark patches plus the named points.
5. Use **Check another capture** with a fresh aligned frame and then a deliberately shifted or zoomed frame. Check that the aligned view matches both landmarks and the moved view fails. Live dry run checks the saved patches on each supported full-client capture. A camera match establishes alignment to that reference. Map choice, tower occupancy and legality still need their own evidence.

No actual Cataclysm coordinates are bundled. The camera checks have been exercised with controlled image changes. Their thresholds and the full placement layout still need calibration against your game view.

## Collect remaining evidence with one planned match

Use **Calibration → Capture game frame** for the full client. Choose one frame for stable states. Choose four or eight frames for transitions or ability effects. After the five-second delay, a burst targets two frames per second while the same capture checks pass. Keep chat and voice overlays clear. Full frames stay local. Review them before sharing. Within one manually played Cataclysm match, capture these groups in order:

| When | Capture together | What it unlocks |
| --- | --- | --- |
| Before entering | Lobby, ordinary offered maps, Cataclysm choice and its visible confirmation. Capture VIP availability only if the ordinary list lacks Cataclysm. | Distinguish lobby, ordinary selection and VIP fallback. |
| While configuring | Solo Fallen, 2×, all five equipped towers, each of the five guide modifiers with its readable name and selection indicator, and the list showing Limitation Makes Creativity excluded. Include loading, ready and the first usable HUD. | Verify setup and match start independently of the HUD. |
| Before early placement | Aligned camera and a moved view. Show the first named Operator slot empty, its visible loadout slot and price, legal and illegal armed previews, the resulting level-0 tower, then two different selected Operators of the same type. Repeat legal and illegal previews for the other loadout types as those placements come up. | Bind camera, the named slot, occupancy, actual selection, and placement mode/legality. |
| During the build | Before/after evidence for each relevant ability. Show Commander levels and identities, Call to Arms, Caravan price and eligibility, its effect and cooldown. Show DJ Green/Red, including a frame with another tower selected, and the ability effects. Include Purple and return evidence only when applicable in the guide. | Bind the actual instance, ability readiness and completion, track state, and rotation timing. |
| During upgrades and late waves | Juggernaut before, during and after the Top path choice. Show auto-skip both ways, the optional skip prompt and a readable last-enemy or Guardian HP observation. | Bind path choice, displayed next level and conditional skips. |
| At the result | Full victory or defeat, reward if shown, Play Again and the next transition. | Identify the actual result and one repeat transition. |

A single match can produce one outcome. Capture the other result in the next naturally different match. Capture a disconnect/rejoin sequence if it occurs. This avoids replaying the full evidence checklist solely for alternate outcomes. The original 192-sample recording already covers the HUD alphabet and five panel headings. [Detailed capture checklist](tds-capture.md)
