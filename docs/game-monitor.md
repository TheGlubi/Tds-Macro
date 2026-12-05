# Game Monitor

On Windows, use the desktop Roblox Player with TDS in fullscreen at 2560 × 1440 on one monitor. Set Windows display scaling and the in-game UI scale to 100%, and use the English UI. The monitor verifies client size, monitor fill, effective DPI and focus. Language and in-game scale are the settings you select in the game.

In TDS Macro, open **Game Monitor** and click **Start monitoring**. Switch back to Roblox and play manually. The worker targets four captures per second. Keep the app visible on a second display to watch readings alongside fullscreen Roblox. On a single display you can collect evidence while the app is behind the game. Clicking the monitor to view it suspends capture and clears the readings. Moving to a different page or clicking **Stop** ends the session.

The confidence column gives the similarity of a supported reading to its reference pixels. Unverified fields show **Unknown**. The selected tower, level and quote need matching panel evidence. **Upgrade availability** describes the observed card state. **Cash covers price** compares the cash and quote from the same screenshot. **Pre-wave** corresponds to the observed `--` counter. A recognized panel does not identify the instance or placement slot of a tower. Game input remains disabled.

## Collect the remaining evidence in one match

1. Hide chat, notifications and overlays with personal details. In **Game Monitor**, check **Save evidence crops for this match**, click **Start monitoring**, then switch to Roblox.
2. Play from the pre-wave screen onward. Leave the wave and cash HUD visible. Let the cash change and reach a comma-formatted balance if possible. The collector saves a distinct cropped sample up to once every three seconds; it suspends when Roblox loses focus.
3. Select the **Operator**, **Shotgunner**, **Commander**, **DJ Booth** and **Juggernaut** one at a time. Hold each panel open for at least four seconds. Where your match allows it, leave panels open before and after upgrades, when you can afford the next upgrade, when you cannot, and at max level or during a path choice. Include a moment with no tower selected.
4. Return to the monitor and click **Stop**, then **Open evidence folder**. Preview the PNG crops before sharing anything. Each PNG has a matching JSON file with its crop coordinates, effective DPI, geometry and capture time. Files stay in your app data folder under `game-monitor-evidence` unless you move or share them. Capture stops at 1,200 samples or approximately 192 MiB of PNGs.

## Current reference coverage

Each field uses its own font and crop. A digit verified in one field cannot supply a reference for a different one. Values are read only when all needed glyphs and the layout match, including punctuation. Higher levels, card variants and other tower panels require their own visual evidence.

| Field | Verified references | Evidence still needed |
| --- | --- | --- |
| Cash | `0 2 4 5 7 8 9 $` | A cash HUD showing `1`, `3`, `6` and a comma. |
| Wave | `0 3 4 / -` | Numbered waves containing `1`, `2`, `5`, `6`, `7`, `8`, `9`, plus a variety of one- and two-digit waves. |
| Displayed tower level | `0 1 2` | Each higher displayed level, especially before and after max level and path choice. |
| Next upgrade price | `0 1 2 3 5 7 $ ,` | Quotes containing `4`, `6`, `8`, `9`. Collect affordable green and unaffordable red cards where possible to check rendering in both. |
| Identity and availability | Operator heading, panel marker and enabled/disabled card appearance | Selected panels and card layouts for Shotgunner, Commander, DJ Booth and Juggernaut. Collect maxed and path-choice states for any tower where they occur. |

The Wave label, `--` and `3 / 40` masks come from the previously supplied screenshots. Only the UI masks ship with the package. The originals and your batch crops stay out of GitHub and Windows CI.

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
