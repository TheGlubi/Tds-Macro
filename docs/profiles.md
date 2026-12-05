# Strategy profile format

Use the [offline demo](../tdsmacro/profiles/offline-demo.json) as a runnable example. The [Teehee profile](../tdsmacro/profiles/teehee-v1-commander.json) preserves confirmed setup and skip rules, provisional placements and unbound source steps.

`schema_version` is 1. `id`, `revision`, `name` and `provenance` identify the strategy. The active session copies a revision when Start is selected. `setup` holds map, mode, modifiers, loadout, speed, calibration ID and named consumable limits. The test range accepts the mock setup included in the demo.

`towers` maps stable IDs to tower type and a named placement. The mock calibration exposes A through D. `actions` is the build sequence. `rules` carries recurring actions with `priority` and a wall-clock `cooldown_ms`. Items with a higher priority are considered first. A waiting timed action does not block a recurring rule. Ability rules may share a `rotation` ID and `spacing_ms`. When multiple members are ready, the scheduler considers the least recently activated member first.

| Field | Meaning |
| --- | --- |
| `kind` | `place`, `upgrade`, `select`, `targeting`, `ability`, `track`, `consumable`, `skip`, `wait`, `camera`, `sell`, or `auto_skip` |
| `target`, `params` | Named tower or consumable and action options, such as `{"level":3,"path":"Top"}` |
| `after` | Preceding action IDs that must have been confirmed |
| `when`, `verify` | Observation predicates for eligibility and visible confirmation |
| `earliest`, `latest` | Inclusive wave bounds |
| `timeout_ms`, `retry`, `late` | Confirmation deadline, observation policy, and behavior after a missed window |
| `review` | The value `required` blocks execution of a recorded draft pending review |

Predicates support `eq`, integer `ge` and `le`, membership `in`, and nested `all` and `any`. Each leaf uses `field`, `op` and `value`. An unreadable value propagates as Unknown until other evidence resolves an expression. Optional skips suppress the current wave if required evidence is unreadable. A prerequisite that depends on a skipped action never becomes satisfied.

The editor validates IDs, dependency order, action prerequisites and expected outcomes, and rejects data that cannot run through the chosen calibration. Fields for future calibration may be carried as source notes without making the profile runnable. `unresolved` contains any remaining required bindings or strategy uncertainties.

## Teehee v1 revision 2

The profile contains executable-schema entries for construction, dependencies, wave windows and observed tower-level outcomes. Placement identities are provisional until bound to the verified diagram. An upgrade level of `"max"` uses the observed tower maximum and blocks when that evidence is unreadable. `null` is accepted only for an explicitly unresolved draft item such as the Shotgunner level assignment, unknown Commander spacing or cooldown. Neither it nor unresolved source flags permit a run. The build timeout and recovery policy describe application handling, while unknown game ability timing is left unset.

## Tower presence and upgrade levels

Use `tower_present` to test whether the named tower is observed at its bound position. A positively empty slot gives `false`. Incomplete evidence or a different tower does not satisfy a presence or absence predicate. `tower_level` is the displayed upgrade level of the intended tower and is unknown when the slot is empty or the identity or level is unreadable. A placed Operator starts at level 0. A target of 2 means displayed level 2. Teehee revision 3 updates its presence conditions and leaves the numeric upgrade targets unchanged.
