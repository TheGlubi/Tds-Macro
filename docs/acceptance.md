# Acceptance status

This release runs an original offline test range on Linux and includes a portable Windows x64 package. The common dispatcher rejects live targets. The editable Teehee source profile is blocked from execution pending verification and calibration.

## Verified offline

| Test layer | Evidence |
| --- | --- |
| Unit, fixture and simulated scenarios | 18 tests passed. Includes schema validation, recorded drafts, native PNG fixtures, occlusion, stale frames, Guardian HP bounds, delayed and dropped input, optional skips, Call to Arms spacing, Caravan during construction, VIP, mismatched setup, disconnect and stale generations. |
| Native desktop using X11 | Confirmed mock victory and reward through desktop capture and OS pointer input. Recovered from a recognized disconnect into a new match. Confirmed delayed input once. Dropped purchase stopped with an uncertain transaction. Unknown screen stopped without speculative input. |
| Independent emergency stop | The second desktop run measured 30.36 ms from injected OS F8 to worker stop observed by the harness. Tk F8 handlers were disabled for this check. The single measurement is Linux-specific. |
| Rendered layouts and tools | Inspected Dashboard, Strategies, Calibration, History and Settings at Tk scales 1.333 and 1.667, approximately 100% and 125%. A native desktop check exercised the action inspector, import/export, draft recovery, template comparison, calibration save and recorded placement. |
| Windows package | A hash-verified CPython runtime and Pillow wheel were assembled and the ZIP passed an integrity check. The bundle includes Python, Tk, Pillow, both profiles, build scripts and notices. |

The [accelerated endurance simulation](offline-soak-results.json) completed 7,200 seconds of simulated match time in 315.45 seconds of wall time. It recorded 387 mock wins and recovered from 56 injected disconnects. File-descriptor count remained 6, and the evidence queue retained at most 30 captures. Run `PYTHONPATH=. python3 scripts/offline-soak.py` to reproduce it. Run `PYTHONPATH=. python3 scripts/desktop-soak.py --seconds 7200 --report soak.json` on a dedicated display for two hours of actual capture and pointer input with periodic fault injection. These tests exercise different layers.

The [native desktop endurance checkpoint](desktop-soak-checkpoint.json) recorded 9 minutes of real Linux desktop operation, 30 mock wins, 4 losses and 5 injected interruptions. The Cloud command session disconnected and the process later exited without a completion report. The two-hour wall-clock run remains unverified.

## Pending

- Native Windows 11 x64 launch, pointer behavior, DPI and hotkey verification.
- Live window discovery, Roblox launch/rejoin and real game-specific observation. The native backends are wired to the owned test range.
- Teehee placement order, exact modifier names, live Commander rotation timing, camera calibration and skip evidence. The editable starter source transcription is marked unresolved.
- Runtime binding of live camera and templates, and live input recording. The editor and recorder operate with the mock calibration, and screenshot annotations are saved as drafts.
- Current authoritative rules review and TDS source verification. See [rules-review.md](rules-review.md).
- Live gameplay validation, including the requested ten continuous attempts. There are no measured live results or win rates.
