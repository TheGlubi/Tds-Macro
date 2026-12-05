# Level-zero verification

Reviewed baseline `7eb9109a590b7c9b39c8683234474ca384cc26f7`. Tested source `4e4b57dbfcd56a8fb45461fa00cb02378e8a5fa9`. The Windows ZIP in build commit `41b8a775a4dc6231cb4e0bb8759511b5d6cb81e0` contains byte-identical application, script and test files from the tested source. The archive passed integrity checks. SHA-256 `a8e68644d7184280e3fba228bea6cce10fe5e79b72b01d8de8d0ceb291589ff7`.

| Check | Result |
| --- | --- |
| Tower state | Requires positive empty evidence for absence, and a confirmed occupant, identity and displayed level for presence. Zero is a valid level. Incomplete or contradictory evidence withholds action. |
| Strict transaction regressions | Correct level-0 Operator confirms placement, can be selected and upgraded to 1, and reaches a target of 2 with two verified upgrades. An unknown identity or level cannot confirm either state. A wrong level-0 tower cannot confirm the intended placement. |
| Shared execution and recorder | The mock places at 0 with a separate occupancy marker. Shared selection, selling and ability checks use normalized evidence. Recorder fixtures distinguish empty-to-0 placement from 0-to-1 and 1-to-2 upgrades. |
| Teehee revision 3 | Placement uses an identity-bound presence verifier. Upgrade preconditions accept identified base towers. The numeric upgrade targets and postconditions were compared with the reviewed baseline and match. Previously saved local profile overrides are preserved. |
| Tests | All 51 tests passed on Linux from source and after ZIP extraction using Linux Python. Prior DJ, emergency-stop, partial cleanup, loading and diagnostic regressions still pass. |
| Windows | No interactive Windows environment was available. The passive capture entry point reported that it requires Windows. The bundled interpreter, Win32 capture and resource measurement remain unverified. [Windows verification procedure](windows-validation.md) |
| Real bindings | No real Windows TDS captures were available. Binding is blocked on a positively empty slot, the identified level-0 Operator, a wrong tower or occlusion, and selected panel images at 0, 1 and 2 with matching display metadata. [Capture checklist and field contract](tds-capture.md) |

Native Linux ran 120.02 seconds under the independent supervisor and passed progress, capture and resource checks. It recorded 6 mock wins, 1 losses and 1 injected interruptions. Independent F8 stopped the native smoke test in 23.12 ms with the pointer button released. The recorded native placement confirmed displayed level 0.

The separate simulated run completed 600 simulated seconds in 35.47 wall seconds, with 35 mock wins and 5 injected interruptions.

Live TDS attempts remain zero. Official rules and guide/demo hosts returned proxy HTTP 403 when rechecked. The original rules gate remains active regardless of passive binding readiness.
