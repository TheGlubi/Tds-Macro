# TDS Macro — Codex implementation handoff
Version 1.0 | Approved product design | 5 December 2026

You are the implementation agent. Build a dedicated, maintainable Windows desktop application that executes predefined Tower Defense Simulator strategies through external input and traditional visual recognition. The product design below has been agreed with the user. Implement it, test it and produce a runnable application with all source code.

The main reference is Natro Macro's concept of a dedicated game automation application. The required product is a TDS application with explicit game-state recognition, conditional strategy actions, visible action verification, recovery and a usable strategy editor.

This document is self-contained for product behavior and architecture requirements. Game-specific pixels, camera positions and recognition thresholds must be measured during calibration; they are not numbers to invent. Sources at the end identify the strategy and relevant documentation.

## 1. Authority, scope and working method

Treat the approved decisions in this handoff as fixed. Do not reopen settled preference questions, replace the strategy, substitute towers, add modifiers or change the unattended-run policy.

Resolve ordinary implementation details yourself and document the reasons. Ask a focused question only if a material strategy ambiguity remains after inspecting its source and demonstration, or a product change would be required. Finish independent authorized work before requesting that answer. Do not stop after producing an architecture proposal or a decorative UI shell.

Use the supplied project workspace. Keep source, build scripts and tests accessible to the user; do not relocate the project into an unrelated cloud-synced directory. Preserve existing work and follow applicable repository instructions.

The user has confirmed that all account requirements for the chosen strategy are satisfied, including ownership and relevant progression. They own VIP map-selection access. Setup still verifies what is visibly equipped and selected; it must not repeat an ownership questionnaire.

Do not contact Roblox, TDS staff, Discord members or other people without explicit user authorization. Do not publish or upload the project externally without authorization.

## 2. Non-negotiable technical restrictions

The runtime application, recorder and strategy conversion must:

- Run locally, without AI, machine-learning models, cloud recognition, API subscriptions or inference services.
- Observe gameplay only through screenshots/rendered pixels.
- Use conventional image processing: templates, colour/pixel tests, thresholding, connected components, edges and other demonstrably non-learned methods.
- Read numbers using deterministic glyph templates or another verified non-ML implementation. Do not introduce Tesseract LSTM, neural OCR, object detectors, language models, trained classifiers or downloaded model weights.
- Interact with Roblox and its launch/leave/rejoin interfaces only through normal external mouse and keyboard actions.
- Never inject scripts or DLLs, change the Roblox client, read game process memory, call game remotes, inspect network traffic, extract internal game state or circumvent anti-cheat.
- Never use Roblox logs, accessibility trees, browser DOM data, developer tools or hidden application state as an alternative gameplay observation channel.
- Never add stealth, input-disguise, anti-detection or anti-AFK-evasion features.

Ordinary OS window metadata, foreground checks, capture APIs, hotkeys and display geometry are permitted for operating the external application. They are not a source of gameplay information. Avoid privileges beyond those actually required; do not add a driver or require administrator access as a default workaround.

Codex may use its development capabilities to write and debug the program. The delivered application's decisions and recording conversion must remain deterministic and model-free.

Dependency downloads during development are distinct from runtime operation. Bundle the necessary runtime dependencies, reference images and local strategy data. The macro must not depend on Google Docs or any other service during a session; Roblox itself naturally still needs its normal connection.

## 3. Verify rules before unattended live operation

This is an explicit user requirement, not an optional warning checkbox.

As of 5 December 2026, permission for the proposed full unattended TDS workflow has not been established. Roblox's Creator Third Party App Policy lists automated gameplay, voting and reward claiming among restricted app functions, but its linked terms describe a particular application program. Assess scope carefully. Do not assert either a blanket exemption for desktop input tools or a universal macro ban without evidence. TDS permission cannot override applicable platform rules.

Review current official Roblox regional terms, Community Standards and relevant app policy/terms, plus authoritative TDS rules or developer clarification. Record dates, original URLs, scope and the conclusion for this actual use: unattended matches, map voting, repeated matches and rewards.

Keep unattended live execution and automatic live repetition unavailable until the review establishes permission. If prohibited or inconclusive, explain the specific unresolved point and retain that restriction. Popular macros, lack of injection, private-server use, community anecdotes and an “accept risk” box are not proof of permission.

Complete the local application, editor, recorder, recognition tools, mock environment and offline tests while this review is unresolved. The review does not require a runtime policy API or network service. Keep the documented evidence locally. Do not claim supervised live input is automatically exempt from applicable rules either.

Enforce the review result at the shared live-execution dispatcher, covering Start, Resume, recorder playback, reconnect and repetition. A disabled Dashboard button alone is insufficient. Imported profiles and restored sessions must not bypass it. Keep mock execution, editing and passive screenshot analysis available; any attended live-input permission must be supported by the review's actual scope.

## 4. Approved product decisions

- A separate Windows application with its own window and taskbar icon.
- Absolutely no overlay on Roblox: no floating controls, drawn placement markers, injected panels or always-on-top status widgets.
- Previews, annotations and calibration markers appear only inside the macro application's own captured-image view.
- Charcoal interface, clear light text, restrained amber accents and top navigation.
- Multiple saved, editable strategy profiles.
- Start, pause, resume and a responsive emergency stop.
- The starter profile follows Teehee v1 using Commander.
- Game speed is 2×.
- Use the five modifiers shown in that guide; exclude Limitation Makes Creativity.
- No consumables in the starter profile. Generic strategy support for consumables is still required.
- Use Support Caravan whenever ready and affordable, with no cash reserve for upgrades.
- If an optional conditional skip cannot be verified, leave that wave unskipped and continue.
- Start from the supported TDS screen already open. If TDS is not open, open it.
- If Start encounters an unmanaged, manually played match, leave/rejoin and begin a fresh match through the normal UI.
- After a disconnect or client closure, reopen/rejoin and begin a fresh match; do not attempt to recover the abandoned server.
- Repeat after both victory and defeat.
- Run until manually stopped: no elapsed-time, win-count or consecutive-defeat cutoff.
- Recognized connection failures may retry indefinitely with capped backoff. There is no three-attempt session limit.
- Unknown screens must not cause speculative input. The original safe-stop requirement still applies.

## 5. Engineering approach and component boundaries

Choose a mature Windows desktop stack that you can package and test reliably. C# with a supported .NET LTS release and WPF is a recommended candidate, not a previously fixed user choice. A carefully selected OpenCV/OpenCvSharp dependency is suitable for classical image processing. Verify actual compatible versions, pin them and audit native runtime contents. Prefer a minimal dependency surface; do not use ML modules or bundle model files.

Document the supported Windows builds, architecture and capture backend. Detect the user's actual setup; do not promise support for untested OS/display configurations. A self-contained release should run without a development IDE or SDK installed.

Keep these concerns separate:

1. Desktop UI and view models.
2. Window discovery, viewport geometry and screenshot capture.
3. Recognition adapters and the observation model.
4. The game-flow state machine.
5. The strategy executor and recurring-rule scheduler.
6. A single serialized input controller.
7. Recorder and deterministic action-draft conversion.
8. Calibration, templates and strategy persistence.
9. Match/session journal, statistics and diagnostics.
10. Offline fixtures and interactive mock environment.

Use interfaces so the same recognition and execution code can operate against recorded frames and a local mock. A mock backend must not become a separate simplified strategy runner.

Keep waits, capture, recognition and recovery work off the UI thread. Cancellation and emergency stop must not depend on a healthy UI or a completed recognition job. Bound queues and dispose native image/capture resources.

## 6. Strategy data and editor contract

Use a readable, versioned, locally stored data format such as JSON. Profiles are data, not arbitrary executable plugins.

A strategy must describe:

- Stable ID, name, schema version, revision and source/provenance.
- Map, mode, solo/team assumptions, exact loadout and variants, modifiers and speed.
- Calibration reference, supported UI configuration and template-pack version.
- Named tower instances and placement/view references.
- Ordered build actions, dependencies and optional branches.
- Recurring ability rules and their priority.
- Preconditions, expected outcomes, timing windows and late-action policy.
- Verification requirements and bounded action-recovery policy.
- Consumable permissions and limits where applicable.
- Compatibility and validation status.

An action needs at least an ID, kind, target, parameters, prerequisites, outcome verifier, earliest/latest eligibility, timeout and retry classification. Support boolean AND/OR conditions, wave ranges, cash thresholds, previous-action confirmation, selected tower state, ability readiness and named visual conditions.

Include place, upgrade-to-level/path, select tower, set targeting, use ability, select DJ track, use consumable, request wave skip, wait-for-condition, named camera preset and sell actions. Selling and consumables must be available to other profiles without silently adding them to Teehee.

Validate missing tower IDs, cyclic dependencies, impossible ordering, unsupported visual predicates, incompatible calibration and unresolved recorded actions. Reordering must update or flag dependencies. Provide undo/redo, duplication, autosave and import/export with validation. Imported profiles must not execute code or write outside their intended data directories.

At session start, use an immutable profile revision. Editing a running profile must not silently alter the current match; apply changes through a clear stopped/paused validation workflow or the next session.

## 7. Starter strategy: Teehee v1, Commander branch

Source [S1], specifically the Teehee - v1 tab. Do not use v2 or the Star Cannon tab.

Compact source transcription:

- Cataclysm; Solo Fallen; Operator, Shotgunner, Commander, DJ Booth, Juggernaut.
- Waves 1–21: first three Operators to level 2, then eleven more individually to level 2; DJ to level 3 on Green; front Operators to level 4; maximize DJ.
- Waves 22–40: one level-2 Commander; front Operators to level 5; two rear level-5 Operators; Shotgunners through levels 3/4; maximize Operators, three Commanders, then top-path Juggernaut.
- DJ changes to Red on wave 25. Purple is a conditional wave-32/final-boss intervention. Keep Juggernaut targeting First.
- Auto-skip before wave 26; skip 26–34, 36 and 38 only with one enemy remaining; never skip 35/37; wave 39 requires Fallen Guardian HP at most 15,000.

Use the placement diagram and its linked demonstration [S2] to bind positions and resolve shorthand. It appears to show fourteen front Operators, two rear Operators, nine Shotgunners, three Commanders, one DJ and one Juggernaut; verify the count when calibrating.

The guide's “Difficulty: Medium” appears to rate execution difficulty; the selected game mode is Fallen. Never select a different mode solely from that label.

Follow the Commander branch. Do not implement Mercenary Base unit configuration or airdrops in this profile. Implement the approved Commander abilities, including recurring Call to Arms chaining and Support Caravan.

The five approved modifier references, in source-image order, are:
1. A crossed-out eye.
2. A green medical plus with a red downward arrow.
3. A bomb with a face.
4. A white wing.
5. A red circle containing a Roblox figure and padlock.

Bind each reference to its actual current in-game name, selected-state indicator and template using a visible label/tooltip. Do not guess a name from an icon; for example, Speedy Enemies and Flying Enemies are distinct names. Store the verified names and templates locally. The excluded sixth modifier is Limitation Makes Creativity. Verify exactly five intended selections.

Resolve the following by inspecting the guide/demo and actual UI before declaring this profile calibrated:
- Exact ordering of unnumbered placement points.
- Whether the Shotgunner shorthand requires all at level 3 before level 4.
- Eligibility boundaries for broad wave groups and the first three Operator upgrades.
- The reproducible visual condition and return-to-track behavior for conditional Purple use.
- How to read the correct enemy's HP and reliably establish one remaining enemy.

“Low Skill Tree” means account perk investment, not base HP. Do not invent a health threshold. The user's requirements are met; do not assume that resolves every optional DJ instruction.

Represent genuinely unresolved source details explicitly and continue unrelated implementation. Ask only a specific remaining question after exhausting the supplied evidence. Do not fill gaps with arbitrary delays, ignore a required mechanic or quietly change the strategy. Calibrating real screen coordinates is expected setup, not an excuse to omit the implementation.

## 8. Game-flow state machine

Define explicit states and legal transitions for at least:

Idle, Preconditions, LocatingTDS, LaunchingTDS, Lobby, SoloNavigation, MapSelection, VIPMapSelection, ModeAndModifiers, Loading, CameraAlignment, MatchReady, InMatch, Results, ReplayRequested, LeavingUnmanagedMatch, Reconnecting, Paused, Stopping, Stopped, BlockedUnknown and Faulted.

A recognizer must establish the state from multiple appropriate visual cues when one cue is ambiguous. Button presence alone must not establish an entire state. Do not infer that every Roblox window is TDS.

Start should reconcile the observed screen:
- Reuse a supported TDS lobby/menu, map selector, loading screen or results screen.
- In an unmanaged manual match, execute the approved normal leave/rejoin route and start fresh.
- Open TDS using the official game destination [S3] and ordinary visible launch controls when needed.
- Resume match progress only within a known, uninterrupted in-process paused match, after rechecking its actual state. A persisted execution ID and similar HUD cannot prove match identity after continuity is lost; use fresh-match handling after a restart, rejoin or other break in continuity.
- Do not start multiple competing Roblox instances or leave stale launch attempts running.

At map selection, inspect the ordinary offered maps first. Choose Cataclysm there if present. Otherwise use the recognized VIP interface. Verify the selected map, then the mode, modifiers, loadout and 2× speed at the screens where each can actually be established. Do not assume a particular UI order that has not been observed.

If VIP selection is temporarily unavailable on a recognized screen, retry that supported flow with limits per attempt. Never substitute another map, purchase access, or fall into an unbounded click loop. A persistent unexplained mismatch needs diagnostics.

Only begin the strategy after match-start and camera checks succeed. Distinguish results, loading and lobby transitions. After a confirmed victory or defeat, record the result once, request Play Again once, observe the transition and continue. A delayed transition is not permission to spam the button.

Login, verification, purchase and security prompts are not ordinary recovery screens. Do not enter credentials, solve challenges or bypass controls automatically; stop inputs and record the blocker.

## 9. Screenshot recognition and observation quality

Every observation must have a value or explicit Unknown result, frame ID, capture timestamp, expected screen region, detector version and quality score. A template score is a similarity measure, not a calibrated probability.

Use region-specific detectors with anchors, masks and scale variants where justified. Avoid full-screen searches for every field on every frame. Support stable readings across fresh frames, configurable thresholds, rejection of conflicting matches and false-positive cases.

Read wave, cash, selected tower/type/level/path, targeting, ability state, buttons, results and reward values using verified non-ML methods. Numeric parsing must handle separators and supported abbreviations conservatively; rounded “K” values must not become fabricated exact balances.

Represent ambiguous abbreviated numbers as intervals only when the display's rounding behavior is verified. Affordability requires a sufficient lower bound; the Guardian HP condition requires an upper bound of at most 15,000. A displayed “15K” must not authorize skipping if it could represent more than 15,000 HP.

Reject stale frames and stale observations. Never treat unreadable cash as zero or reuse an old balance as current. Test capture failures, blank/black frames, changing viewport geometry, animation and occlusion. A static scene is not automatically a frozen game; use state-appropriate progress timeouts.

Use the three different failure policies:
1. Optional skip evidence unreadable: suppress that wave's skip, log it and continue independently verified actions.
2. A required field unreadable: withhold dependent actions, attempt bounded observation recovery and stop safely if necessary.
3. Whole screen unknown: release/stop input immediately, observe for a short bounded transition grace period without clicking, then stop with diagnostics if still unknown.

Detecting “one enemy left” must not mean that one visible enemy was found while others might be offscreen or occluded. Prefer a verified visible counter if available; otherwise prove the alternative visual method covers the condition. Enemy HP must be tied to the correct enemy and frame, not a nearby unit or stale hover panel. If the conditional skip cannot be established, the user's approved fallback is no skip.

## 10. Input transactions, focus and safety controls

All input uses one arbiter. Each action follows: verify prerequisites and target; send a short input sequence; observe; confirm expected outcome; then record completion.

Store target state for actions such as upgrade-to-level and set-targeting. Reconcile before retrying. Successful event submission by the OS is not proof that the game applied it. Cash changes alone are not sufficient proof of a particular placement or upgrade.

For placements, verify the preview and confirmed tower before another purchase. For upgrades, inspect the intended tower and resulting level/path. For abilities, confirm the appropriate cooldown/effect. For Play Again, look for the next state. For consumables, verify the count/effect and never blindly repeat an uncertain spend.

A delayed confirmation must not create a duplicate tower, an extra upgrade or duplicate consumable use. If the result cannot be reconciled, mark the action uncertain and stop or use its explicitly safe recovery.

Normal global mouse/keyboard input is accepted. Background control with an independent pointer was not requested. Bring the intended window forward through normal OS behavior and verify the target before sending input. Never continue a gameplay transaction into the macro's editor, another application, a chat field or a purchase dialog. If foreground cannot be established, withhold input; do not use hidden input channels.

Start may minimize the app and activate Roblox. Calibration and preview annotations remain inside the separate app window. Stop/pause hotkeys must work without an overlay. Detect conflicts in configured hotkeys.

Emergency stop cancels pending work, prevents new actions and releases only input held by the macro. A watchdog should release held input if the worker fails. Handle partial input submission and startup cleanup. Do not trap or disable the user's keyboard/mouse.

Pause releases input and does not pause TDS. Resume must re-observe wave, cash, screen and tower state, and re-evaluate timing windows. Do not burst-execute overdue actions. Mark actions explicitly as still-valid, optional, already-satisfied or too late.

## 11. Camera, display and placement calibration

Provide a guided calibration wizard in the application:
- Discover the game client area and display/DPI scaling.
- Detect supported fullscreen/windowed configuration and UI language/scale.
- Capture a reference view and stable map landmarks.
- Define HUD/panel regions and template/glyph samples.
- Mark named placement and tower-selection points on the app's screenshot preview.
- Bind modifiers, loadout icons, level/path indicators and ability controls.
- Test individual recognition checks and allowed inputs with clear feedback.
- Save and validate the calibration with the profile.

Support saved resolution presets through separate or explicitly verified transformed calibration. Do not claim arbitrary resolution support by scaling every click proportionally. Window borders, multiple-monitor coordinates, DPI changes, camera perspective, zoom and UI scale need correct conversion.

Use a repeatable camera setup through ordinary controls and a visual alignment check before each match. Support named views if necessary. If the fixed view cannot cover required placements, introduce a verified preset sequence without altering the strategy.

Store placement coordinates relative to the calibrated viewport and reference landmarks. Avoid inventing hidden world coordinates. Verify tower selection using position and visible panel evidence; logical IDs are local labels, not Roblox internal IDs.

On reconnection, revalidate the newly created window and camera. A saved calibration is not proof that the current view still matches. If the environment differs, report the specific mismatch. Do not place towers with an uncertain transform.

## 12. Scheduler, abilities and timing

Maintain separate wall-clock, observed game-progress and speed-aware ability timing. Session duration and recovery delays use wall time. Do not globally halve UI timeouts at 2×.

The build sequence, DJ rules, skip conditions and recurring Commander abilities remain logically active together. Serialize their actual UI transactions. A wait for cash or wave must not monopolize the input controller or block abilities.

Complete the current transaction before switching tasks, except for emergency cancellation. Check deadlines and explicit priorities. Maintain selection context carefully when moving between towers.

Call to Arms must be a rotation with verified activation and intended spacing, not simultaneous activation of every ready Commander. Use the current visible mechanics and measured behavior; handle delayed readiness and interruptions without assuming success.

Support Caravan is eligible whenever ready and affordable. Do not reserve cash for the next upgrade or Juggernaut. It may delay construction. Once its transaction completes, refresh cash before another purchase. Avoid scheduling duplicates while its first request is pending.

Use Green/Red/Purple behavior only according to the verified starter-profile rules. Include recurring Green ability activation while appropriate and Red ability use for defense reduction; selecting a track alone does not satisfy an ability-use instruction. Resolve exact eligibility and any applicable wave-32 cooldown reservation from the source and visible mechanics. Preserve the confirmed Red wave transition and use a calibrated trigger for any reactive switch. Returning from an optional intervention needs an explicit rule, not an assumption.

Wave skips are independent conditional actions with exactly-once request bookkeeping per wave and recognition of whether a request actually took effect. Disable any persistent game auto-skip before the protected late-wave phase and verify the state. Never allow a previous wave's delayed skip action to execute in a later wave.

## 13. Strategy recording

Implement both recording and manual editing. The starter strategy comes from the document, so the user need not record a full match merely to obtain the first profile.

Recording should capture authorized game-focused input, timestamps and relevant screenshots. Add recognized observations when available. It must not capture unrelated application typing, credentials or general desktop activity. Pause capture on focus loss and exclude the macro's own generated events where appropriate.

Convert recordings through explicit recognition rules into reviewable semantic action drafts. Preserve original evidence and the proposed interpretation. Do not infer player intent from timing alone.

Examples of draft output include a named placement, an upgrade to an observed level, a targeting change or an ability activation. Observed cash is evidence, not automatically the future minimum threshold.

Show confirmed actions, review-needed actions and unclassified input separately. Let the user correct targets, order, conditions, verification, deadlines and repeat rules. Provide optional annotation hotkeys for camera changes or important events.

No unattended strategy may depend on unresolved required raw input or guessed conditions. A small calibrated input sequence can be the implementation of an action, but the profile must still have surrounding conditions and a verifier.

The recorder, manual editor and bundled starter profile all use the same schema and executor. Do not build separate playback engines.

## 14. Standalone UI specification

Top navigation: Dashboard, Strategies, Calibration, History, Settings.

Use a coherent charcoal/neutral palette, light readable text and amber emphasis. Establish reusable spacing, typography, controls, tables and state colours. A possible implementation palette is background #16181C, surface #22262C, text #F2F3F5, muted text #AAB0BA and accent #E4A64B. These are engineering style defaults, not mandatory exact user-selected colour values.

Use amber sparingly for active controls, selection and progress. Use clearly distinguishable success/error states, including text labels rather than colour alone. Provide keyboard navigation, visible focus, sensible resizing and readable DPI scaling.

Dashboard:
- Strategy selector and prominent Start/Pause/Resume/Stop controls.
- The currently recognized state and a plain-language status.
- Current action and next prerequisite, such as waiting for a known cash threshold.
- A game preview inside the app, with optional in-app diagnostic annotations.
- Confirmed session wins/losses/interrupted matches, elapsed time, coins and rates.
- A compact chronological activity feed.
- Reconnection attempt number and next retry delay when applicable.

Strategies:
- Profile list and settings.
- Action list grouped by phase/wave with reorder and validation feedback.
- Placement reference and selectable tower labels.
- Inspector for conditions, target state, verification and failure behavior.
- Recorder controls and draft review.
- Import/export, duplicate, undo/redo and validation.

Calibration:
- Clear steps, reference/current image comparison and detector previews.
- Explain which part failed, rather than a generic calibration error.
- No transparent or always-on-top screen overlay.

History:
- Match rows with profile revision, outcome, duration, confirmed rewards and failure/recovery reasons.
- Open the relevant action evidence and screenshots.
- Export a local diagnostic bundle without uploading it.

Settings:
- Hotkeys, supported display profiles, capture/recognition tuning and local retention.
- Keep advanced technical details out of the normal run flow.
- Do not add unapproved automatic loss/time limits.

During unattended operation, do not present routine questions that block the loop. Use the approved automatic handling or safe-stop state and preserve the explanation for later inspection. No dummy charts, invented statistics, placeholder buttons or features presented as complete when they are not functional.

## 15. Journal, statistics and persistence

Use a durable local journal for sessions, matches, state changes, actions and verification outcomes. SQLite plus readable export files is a reasonable option; choose and document a suitable local format.

Each action record should identify its session/match generation, profile revision, observation/frame IDs, intended target, status, actual input attempt, verifier outcome, retry reason and timing. Include crop-based evidence where useful.

Distinguish planned, sent, confirmed, uncertain, skipped and cancelled actions. A result screen can only be committed once per match. A reconnect must not double-count it.

Record confirmed coins from visible reward evidence. Do not use the guide's advertised reward as a measured result. Unknown rewards remain unconfirmed; optional estimates must be visibly separate. Session rates must state their wall-time basis, including loading and recovery as appropriate.

Persist settings/profile edits atomically and retain recoverable backups. Validate schema migrations. Bound log storage, frame buffers, screenshot history and task queues; rotate or prune by explicit retention settings without erasing needed current incident evidence.

A fresh match gets a new execution generation. Cancel all older callbacks and input requests, clear tower instances, action progress, wave/cash observations, selected panels, cooldown schedules and match timers. Retain calibration, profile selection, confirmed session statistics and diagnostic history.

A macro-app crash should not automatically begin clicking when the app next opens. Restore the visible session report, release any tracked input safely and wait for an explicit Start, then reconcile the game state.

## 16. Recovery and indefinite operation

Implement recognized, bounded recovery routines for ordinary loading delays, missed inputs, known popups, recognized disconnect screens and client closure. Use positive screen evidence and expected transitions.

There is no maximum session length, defeat streak or global reconnect count. Connection attempts should have individual timeouts and increasing capped delays. Keep one active recovery workflow, cancel stale work and avoid accumulating clients or processes.

A recognized temporary network failure can retry indefinitely. An unknown dialog cannot be treated as a network failure just to keep clicking. Safe stopping on an unknown screen or essential unrecoverable mismatch remains required.

An interrupted match is abandoned. The next joined match starts the strategy from its initial state. Do not restore old wave progress into the new game.

Make the controller responsive during waits, captures, failure reporting and backoff. Do not busy-loop. Record enough information to distinguish a strategy defeat, missed input, unreadable screen, bad camera, source mismatch and connection failure.

## 17. Offline mock environment and test layers

Build a local interactive mock UI before sending automated inputs to the live game. It should render map selection, VIP selection, configuration, loading, match HUD, placement/upgrade panels, ability states, results and recovery screens.

The production runner must observe rendered pixels and send the same external input path. The mock must not pass wave, cash, tower levels, button coordinates or hidden state directly to the runner. A separate test harness may use mock internals as its oracle and fault injector.

Use three complementary layers:
- Unit tests for schemas, scheduling, timing, state transitions, parsing and reconciliation.
- Recorded screenshot fixtures, including negative/ambiguous cases, for recognition.
- Interactive integration tests through capture, recognition, executor and OS input.

Cover delayed and dropped input, delayed confirmations, duplicate-looking targets, overlays/occlusion, stale captures, wave transitions during a transaction, wrong maps, unavailable VIP, incorrect modifiers, insufficient cash, both outcomes, unknown screens, disconnections and changing display geometry.

Allow reproducible seeds and scenario scripts. Accelerate mock runs with a controllable test clock where useful, but also test real wall-clock behavior and the real input/capture path. Do not call a direct state injection an end-to-end test.

Mock visuals should be representative, but passing the mock does not establish live TDS recognition or win rate. Real screenshot fixtures and permitted supervised gameplay are distinct evidence.

## 18. Acceptance criteria

A. Deliverable and restrictions
- The application launches on the documented Windows target without an IDE.
- Source, exact dependencies, licences, build instructions and runnable release are supplied.
- Runtime decisions and recording conversion use no models or external services.
- No Roblox overlay, internal-state access, client modification or hidden input path exists.
- Unattended live execution respects the documented rules-review gate.
- Start, Resume, playback, reconnect and repeat all enforce that gate at dispatch, while offline tools remain usable.

B. Editor and recorder
- Profiles can be created, edited, duplicated, reordered, saved, reopened and exported.
- Invalid dependencies and unresolved required recording actions are caught.
- Recorded actions and manual actions execute through the same engine.
- Calibration markers appear only in the app preview.

C. Input correctness
- Delayed confirmation does not duplicate a successful placement, upgrade or spend.
- An already-satisfied target state is recognized.
- The wrong tower panel cannot authorize an upgrade.
- Caravan and construction serialize correctly, with no upgrade cash reserve and fresh balance checks.
- Pause/resume does not burst overdue actions.
- Emergency stop is independently observed within a measured target of 250 ms, cancels queued input and releases macro-held controls; disclose actual measurements.
- No old-generation command can act after restart/rejoin.

D. Starter-profile behavior
- Cataclysm, Solo Fallen, exact loadout, five verified source modifiers, exclusion of Limitation Makes Creativity and 2× speed are checked.
- Protected waves never receive skip input.
- Unreadable optional skip evidence suppresses that wave's skip while other verified actions continue.
- Wrong-enemy or stale HP cannot satisfy the Guardian condition.
- A rounded HP value whose possible range crosses 15,000 cannot authorize the Guardian skip; test the threshold boundary explicitly.
- Commander rotation and Caravan continue while construction waits.
- Mercenary-only actions and consumables are absent from this profile.

E. Startup and recovery
- Starting from supported screens works; absent TDS can be opened.
- An unmanaged manual match is left/rejoined before a fresh strategy run.
- Victory and defeat both lead to the repeat flow.
- Repeated recognized disconnects recover without a three-attempt or defeat cutoff.
- Backoff, memory use, process count and cancellation remain bounded.
- Unknown screens cause no speculative clicks.

F. Evidence and stability
- Repeat result detection records one outcome/reward.
- Unknown rewards remain unknown.
- Calibration mismatch is detected before unsafe placement.
- Run a meaningful multi-hour mock soak with recurring failures; record memory/handle/task trends.
- Test all five in-app screens at the supported display scales and inspect actual rendered layouts.

Before claiming live readiness, complete the rules review, actual calibration and permitted supervised live validation of this exact profile. Target a documented batch of at least ten consecutive full attempts at 2×, without silently excluding failed attempts. Report wins, losses, interventions, recovery failures and precise causes. Any attempt requiring manual rescue fails automation acceptance even if it eventually wins. Distinguish a correctly executed strategy defeat from an automation failure. Ten attempts are validation evidence, not a statistical guarantee. A failed attempt requires diagnosis; a mock win must never count as a live win.

If access, rules or genuine game UI evidence prevent live tests, deliver the completed offline work and label live readiness unverified. Do not fabricate captures, rewards, performance measurements or completed gameplay.

## 19. Implementation sequence and final handoff

Work in coherent milestones and keep the application runnable:
1. Inspect workspace, record approved requirements, choose stack/dependencies and document rule-review status.
2. Build the real application shell, profile schema, cancellation/input boundary and mock.
3. Complete capture, observation quality, state machine and transaction verification against the mock.
4. Implement calibration, visual editor and recorder through the common schema.
5. Encode the starter profile and resolve its actual source/UI bindings.
6. Implement launch/rejoin/repeat behavior, abilities, journal and statistics.
7. Run offline integration, failure and soak tests; fix concrete failures.
8. Complete permitted live verification when prerequisites are available.
9. Package and deliver the source, runnable build and truthful acceptance report.

Do not interpret milestones as permission to abandon required later features. Continue until the authorized scope is complete or a specific external blocker prevents the remaining work. Avoid repeated broad redesigns and unnecessary user questions.

Provide at least:
- Source solution/project, pinned dependency manifests and build/release scripts.
- Runnable Windows package and launch instructions.
- The editable Teehee v1 Commander profile and associated calibration/template data.
- Offline mock, scenarios, fixtures and automated tests.
- README, architecture overview, profile-format documentation and calibration guide.
- Local rules-review record with dated sources.
- Acceptance report separating offline-tested, screenshot-verified, live-verified and unverified items.
- Known limitations, unresolved source details and precise steps required to resolve them.
- A concise user-facing summary of what actually works and how to start/stop it.

Use accurate status labels. A polished shell with simulated statistics is not completion. A passing mock is not proof of unattended live reliability. A live run with unreported manual rescue is not unattended validation.

## 20. Sources

[S1] Approved strategy source, Teehee - v1 tab:
https://docs.google.com/document/d/1ZW3vM8qrDyfPkrf6kcFZqwFrzbgKdH8U_nQhZVVlFSg/edit?tab=t.0#heading=h.o3zy2cythek

[S2] Demonstration linked from that tab; inspect it before using it to resolve shorthand:
https://youtu.be/sL9lI2BWExE

[S3] Official TDS launch destination:
https://www.roblox.com/games/3260590327/Tower-Defense-Simulator

[R1] Roblox Terms for the EEA, UK and Switzerland:
https://en.help.roblox.com/hc/en-us/articles/52986395990932-Roblox-Terms-of-Use-for-the-European-Economic-Area-the-United-Kingdom-and-Switzerland

[R2] Roblox Community Standards:
https://about.roblox.com/community-standards

[R3] Creator Third Party App Policy:
https://en.help.roblox.com/hc/en-us/articles/37924211313044-Creator-Third-Party-App-Policy

[R4] Creator Third Party App Terms:
https://en.help.roblox.com/hc/en-us/articles/15887203369620-Creator-Third-Party-App-Terms

[R5] Official TDS developer and community entry points; public pages alone have not established macro permission:
https://paradoxum.gg/
https://discord.com/invite/tds

[T1] Windows input API:
https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput

[T2] WPF:
https://learn.microsoft.com/en-us/dotnet/desktop/wpf/overview/

[T3] .NET LTS candidate documentation; verify supported SDK/runtime at implementation:
https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/overview

[T4] OpenCV template matching and OpenCvSharp:
https://docs.opencv.org/4.x/d4/dc6/tutorial_py_template_matching.html
https://github.com/shimat/opencvsharp

[T5] OCR dependency audit reference explaining Tesseract's neural engine:
https://tesseract-ocr.github.io/tessdoc/

[G1] Supporting game-mechanics references; live UI and the selected source strategy still require verification:
https://tds.wiki/w/Commander
https://tds.wiki/w/Modifiers

