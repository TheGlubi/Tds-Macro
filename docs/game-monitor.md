# Game Monitor

On Windows, use the desktop Roblox Player with TDS in fullscreen at 2560 × 1440 on one monitor. Set Windows display scaling and the in-game UI scale to 100%, and use the English UI. The monitor verifies client size, monitor fill, effective DPI and focus. Language and in-game scale are the settings you select in the game.

In TDS Macro, open **Game Monitor** and click **Start monitoring**. Switch back to Roblox and play manually. The worker targets four captures per second. Keep the app visible on a second display to watch readings alongside fullscreen Roblox. On a single display you can collect evidence while the app is behind the game. Clicking the monitor to view it suspends capture and clears the readings. Moving to a different page or clicking **Stop** ends the session.

The confidence column gives the similarity of a supported reading to its reference pixels. Unverified fields show **Unknown**. The selected tower, level and quote need matching panel evidence. **Upgrade availability** describes the observed card state. **Cash covers price** compares the cash and quote from the same screenshot. **Pre-wave** corresponds to the observed `--` counter. A recognized panel does not identify the instance or placement slot of a tower. Game input remains disabled.

**Teehee dry run** displays strategy candidates and their evidence checks during monitoring or local recording replay. [Dry-run, camera calibration and capture instructions](strategy-dry-run.md)

## Recognition coverage

The reader uses the same panel logic for Operator, Shotgunner, Commander, DJ Booth and Juggernaut. It reads the displayed level 0–7 and the displayed next price, including discounts and commas. The HUD recognizes all ten digits in wave and currency fields, pre-wave `--`, and cyan final-wave numbers. A legible **Fully Upgraded!** label with a matching card has no next price or affordability reading. A gray card with a readable red price is **Disabled**. If panel evidence is missing or unreliable, the tower fields read **Unknown**. A blank result supplies no placement, upgrade-path or tower-instance information.

Only binary masks of the verified HUD glyphs, tower headings, panel marker and labels travel with the package. The evidence collector blacks out the tower portrait band that contained the voice-chat overlay in the recording, while retaining the crop coordinates and useful UI bands. The original PNG/JSON pairs and the private validation labels stay outside the repository and Windows CI.

## Validation on the recorded match

Both archives contained 192 distinct, complete PNG/JSON pairs in total. Before extracting masks, 50 frames were reserved for visual labeling and validation, using samples throughout the match and including all five towers. The other 142 frames formed the reference pool. No reserved sample contributed masks.

| Field | Correct / readable | Accuracy on readable fields | Unknown out of 50 | Incorrect readings |
| --- | ---: | ---: | ---: | ---: |
| Wave | 47 / 50 | 94.0% | 3 (6%) | 0 |
| Cash | 49 / 50 | 98.0% | 1 (2%) | 0 |
| Selected tower | 27 / 27 | 100% | 23 (46%) | 0 |
| Displayed level | 27 / 27 | 100% | 23 (46%) | 0 |
| Next upgrade price | 25 / 26 | 96.2% | 25 (50%) | 0 |
| Upgrade availability | 26 / 26 | 100% | 24 (48%) | 0 |
| Affordability | 24 / 26 | 92.3% | 26 (52%) | 0 |

Unknown counts include expected blank fields. In the validation set, 23 frames had no selection, one selected tower was fully upgraded, and one card was in transition. The recording's only level-7 frame supplied reference evidence, so level 7 was checked on that reference and in a synthetic regression. The validation is on separate frames from one match, with limited independent examples for some states. These rates describe replay of the recording on Linux. Windows CI runs the packaged regression and GUI checks with synthetic public fixtures.

## Collect a local evidence batch

In **Game Monitor**, turn on **Save evidence crops for this match** before clicking **Start monitoring**. Keep the HUD visible and hold a selected panel open for at least four seconds during manual play. The monitor saves a distinct cropped sample up to once every three seconds while Roblox is focused. Stop the session and use **Open evidence folder** to review the PNG/JSON pairs. They stay under `game-monitor-evidence` in your local app data. Review the crops before sharing. Capture stops at 1,200 samples or about 192 MiB of PNGs.

## Measure recognition against a private recording

Keep the original PNG/JSON pairs and hand-written labels outside the checkout. Reserve validation frames before extracting any reference masks. Prefer different portions of the match over near-identical neighboring frames. Manually read the validation crops and save the expected values in a separate local JSON file:

```json
{
  "reference": ["sample-0001", "sample-0002"],
  "validation": {
    "sample-0010": {"wave": 3, "cash": 578, "tower": "Operator", "level": 2, "quote": 1250, "card": "disabled", "cash_covers_quote": false}
  }
}
```

These numbers illustrate the format. Include a field only if you reviewed it. Use `null` when the field should be unknown. Mark a readable value even when the app fails to recognize it. From the project or extracted package directory, run the following PowerShell command with your local paths:

```powershell
$env:PYTHONPATH = "."
.\python\python.exe scripts/evaluate-game-monitor.py "C:\private\evidence" "C:\private\manual-labels.json"
```

The report contains only aggregate field counts. Accuracy when reported measures correct readings among emitted values. Accuracy on readable samples also counts abstentions as misses. The unknown rate includes both correct rejections and missed readable values. Keep overlays out of any derived masks and share aggregate counts without the source images or individual labels.
