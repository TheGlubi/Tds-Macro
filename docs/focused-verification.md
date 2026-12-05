# Focused pass verification

Reviewed baseline `e2cd5a22e972c38911daf564abe2fc95516652f9`. Tested source `9f0febbcabfc1b32e12790f868bcd883b52fa2f0`. The ZIP in build commit `4cbe9298f8e376a0914e865066b5fa994c8e2e7b` contains byte-identical source, verification scripts and tests from that source. Its SHA-256 is `354981309acf1958dbb4573f4147bd3c574b04452d5ff618a2383081ce532742`.

| Area | Result |
| --- | --- |
| Wave 25 | The actual Teehee Red rule completed once in a simulated binding when Red was already active. Caravan confirmed before subsequent construction, with one Commander selection and no DJ reselection. A second test completed the multi-click track change first and then confirmed Caravan and construction. |
| Runner safety | The original listener and partial-input regressions passed. New transaction fixtures verify loadout identity, armed mode, legal preview, placed tower identity, panel identity, fresh upgrade price, level and path. Contradictory evidence, an unknown screen during a reserved transaction, and emergency stop cancel dispatch. |
| Endurance fault detection | A run with early outcomes followed by a freeze fails while the capture stream remains fresh. Separate cases reject a dead worker, stale frames, and a hung UI child process. Legitimate reconnect backoff stays inside its own limit. |
| Verification reports | A child that printed to stdout and raised a Python exception retained stdout and the stderr traceback. A distinct exit status of 17 propagated through the Python verifier. The Windows wrapper now calls the same verifier. |
| Package and Windows | All 45 tests passed on Linux at the source and again after ZIP extraction using Linux Python. ZIP integrity and internal files were checked. No Windows desktop was available, so the bundled Windows interpreter, PowerShell wrapper, capture backend, and working-set and handle measurements remain unverified on Windows. |
| Passive integration | A Windows capture entry point and Calibration workflow are implemented. Synthetic capture metadata, focus changes, blank images, and guarded tower transactions were tested. No game capture was collected. See the individual [capture and guide checklist](tds-capture.md). |

## Endurance results by test layer

- **Native Linux desktop:** [180.03 seconds](focused-native-endurance.json) with live worker, fresh captures and continuing progress. The run logged 10 mock wins, one loss, and two injected interruptions. Nine file descriptors and four threads at each sample, with memory-growth checks passing. The native smoke tests also observed no new input during pause or after losing focus, confirmed a result after resume, and observed independent F8 stop in 31.87 ms with the pointer button released.
- **Simulated:** [1,800 simulated seconds](focused-simulated-endurance.json) in 96.07 wall seconds. The rendered-range harness recorded 99 mock wins and recovered from 14 injected disconnects. Pointer dispatch and time in this run were simulated.
- **Live TDS:** Zero attempts. The official rules, guide and demo destinations still returned proxy HTTP 403 when rechecked. Game detectors, real calibration, and permission to dispatch input remain unresolved. Live input stays disabled.
