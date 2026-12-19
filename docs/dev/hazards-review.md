# Code hazards -- verified review list (council-review, 2026-09-30)

Each item was asserted by a reviewer, then independently verified against the
code and the repo's rules by a read-only agent on ryzen-nobara. "Needs Fusion"
means the logic is confirmed but the observable outcome depends on runtime
behaviour that can only be tried on ADSKMVG91G2F5W or g16win.local.
Decide per item: fix / defer / won't fix.

Legend: severity = crash | wrong result | silent no-op | cosmetic | hygiene.

## A. Confirmed, crash-class

### 1. shareDocument calls exit(0) inside an event handler -- FIXED e7fede8, issue #9
- Where: commands/shareDocument/entry.py:150-157 (`if shareLink == "": ui.messageBox(...); exit(0)`), busy bar shown at :142, hidden only at :204.
- Scenario: share API returns an empty linkURL -> message box -> SystemExit escapes `except Exception` (event_utils.py:83 and :216 alike) -> Fusion either terminates the Python host, shows an unhandled-exception dialog, or (if `site` is not imported) NameError is swallowed. In every case the progress bar stays up.
- Severity: crash / stuck UI. Only `exit(`/`quit(` in the add-in (the sys.exit in _color_picker_subprocess.py is a child process, fine).
- Fix: `progressBar.hide(); return`, and hide in the except branch too. Zero risk, no Fusion run needed.
- Test: AST check in test_command_contract.py -- no exit/quit/sys.exit under commands/**/entry.py.

### 2. Assign Drawing Number opens and closes a document inside execute (rule 6) -- FIXED 5650f04 (dated exemption + AST guard, #10); side effect FIXED 9783978 (#11)
- Where: commands/assigndrawingnumber/entry.py:314 -> `_sync_drawing_number_to_source_design` :442 `app.documents.open(source_data_file, False)` ... :500 `source_doc.close(False)` in finally, when the source design was not already open. Command is ENABLED by default.
- Scenario: drawing whose source design is closed -> Assign -> number is stamped (persisted), then an invisible open + MFGDM write + close inside command_execute. 11cfc51 recorded a native crash on this shape.
- Severity: potential crash (native, no traceback); the stamp itself is safe because it happens first.
- Fix: execute records the DataFile only; open/walk/close from Timer -> fireCustomEvent after destroy (pattern: assemblypalette, dochistory), pump after close. Medium risk; Fusion verification required (device + channel).
- Needs Fusion: whether the invisible open + close actually faults on current builds.
- Test: AST guard "no .close( inside a function registered on .execute" with a KNOWN_* allowlist holding {assigndrawingnumber, versiondiff} that shrinks.

#### Probe result (tools/fusion_probes/close_in_execute_probe.py)
- macOS, build 2706.0.97 (channel not recorded -- say which), 2026-09-30: modes
  A (open+close inside execute), B (inside commandCreated), C (deferred via
  Timer -> custom event) and D (C + 250 ms pump + re-acquire) all OK: both
  markers present, Fusion alive, parent document isValid=True. The invisible
  open + close inside a command event did NOT fault on this build.
- Side effect observed in every mode: the invisible open fires the
  app-level documentOpened event, so Show In Location ran
  Dashboard.ShowInLocation for the *sibling* document (the Data Panel jumps
  away from the user's document) and Match Units ran its open-time check.
  Assign Drawing Number's silent open of the source design will do the same
  whenever those commands are enabled. Separate follow-up: documentOpened
  handlers should ignore documents that are not the active one.
- g16win.local (Windows 11), same build 2706.0.97, 2026-09-30: A, B, C, D
  all OK -- identical to macOS. (B ran the pre-fix probe, so it did not
  terminate on its own; the result is valid.) Show In Location was not
  enabled there; Match Units' documentOpened check fired in every mode.
- Event-timing observation: the sibling's documentOpened event was delivered
  at different points relative to our markers -- during open() on macOS
  mode A, after close() on Windows mode A, and BETWEEN "before close" and
  "after close" on Windows modes C/D, i.e. inside our close() call. A
  documentOpened handler in another command can therefore run against a
  document that is invisible and already being closed. Match Units survived
  it here, but this is the stale-handle shape rule 3 warns about, and it is
  a second reason for documentOpened handlers to bail unless
  args.document is app.activeDocument.
- Still to run: the other channel on either machine (both runs were
  2706.0.97 -- state which channel that is), then one real Assign Drawing
  Number run on a drawing whose source design is closed (the probe opens an
  unrelated sibling, not a referenced source).
- If those also pass: keep the code in both commands, add a dated comment
  citing this result, and record them in an explicit rule-6 allowlist of a
  new AST guard rather than restructuring.

### 3. Version Diff opens and closes a document inside execute (rule 6) -- CLOSED: probe modes E and F passed on macOS and Windows, both channels, 2706.0.97 (2026-09-30). Joins the dated exemption. Its disabled default is now a product decision for the owner, not a safety one -- not acted on.
- Where: commands/versiondiff/entry.py:518 `app.documents.open(compare_data_file, True)` -- VISIBLE -- then :555 / :603 close, all in command_execute, no pump. Ships DISABLED and lessons.md says "must not be enabled as-is".
- The A-D probe runs opened invisibly, so they say nothing about this site. Probe modes E (visible open + close in execute) and F (visible + re-activate parent + 250 ms pump before close) were added for it. Run E and F on both channels; if E faults and F passes, the minimal fix is to re-activate the parent and pump before the close (Bottom-Up Update's shape); if both pass, Version Diff joins the dated exemption; if both fault, defer via Timer -> custom event.
- Three further close-in-execute sites surfaced by the new AST guard and pinned in KNOWN_CLOSE_IN_EXECUTE_SITES: globalParameters/entry.py and linkGlobalParameters/entry.py (invisible open + close -- the probed shape, exempt on the same evidence as item 2) and bottomupupdate/entry.py (visible open at :1429, closes at :1067/:1091 inside the pumped loop -- years of production use; the reference for mode F).

## B. Confirmed, wrong result

### 4. Flatten Surface pattern can come out rotated 180 degrees between runs -- FIXED dc0de42, #12
- Where: commands/flattensurface/flatten.py:1298-1317 `tightest_box_angle`; strict `area < best_area` on a rectangular hull ties 4 ways and FP noise picks the winner; the landscape step only merges the +-90 pair, leaving theta vs theta+180.
- Reproduced: 1e-7 cm jitter on a 10x4 rectangle, 2000 trials -> {0, 180}; tilted -> {30, 210}; portrait -> {90, 270}. Same shape, so nothing else is wrong.
- Fix (prototyped, pure Python): after the landscape adjustment normalise `best_angle = (best_angle + pi/2) % pi - pi/2` and snap `pi/2 - abs(angle) < 1e-6` to -pi/2. Non-degenerate shapes unchanged (rotations differing by pi are the same box).
- Risk: low; no Fusion run. Existing tests pin only extents (test_tightest_box_always_lands_landscape passes for both 90 and 270).
- Test: jitter loop asserting one angle class for landscape/portrait/tilted; equivalence to the old function up to a pi rotation on random convex polygons.

### 5. Global Parameters can save a row with a blank Name -- FIXED b405651, #13
- Where: commands/globalParameters/entry.py -- validator :943-945 skips blank names (`if not name_val: continue`), but `_collect_rows` :296-303 does not; consumers `_upsert_user_param` :410-412 (`itemByName("")` -> None -> `add("")`) and `_create_parameters_document` :537-539.
- Scenario: the table always starts with one blank row (:750/:890); fill nothing or only a value -> OK -> areInputsValid True -> add("") raises -> generic error box. Update mode deletes every existing parameter not in the dialog FIRST (:446-455) before the add raises; params_doc is unsaved so nothing persists, but the user gets an error instead of a message.
- Severity: wrong result / error dialog; nameless parameter if Fusion accepts "" (needs Fusion: try `design.userParameters.add("", ...)` in Text Commands).
- Fix: one line in `_collect_rows` mirroring the validator. Better: extract "row dicts -> parameter list" into an adsk-free helper and test it (globalParameters has no tests at all).

### 6. Sketch Repair always says "Sketch repaired." -- RESOLVED by removing the command, #22
- Where: commands/sketchfix/entry.py:128-130 -- both `executeTextCommand` return values discarded, confirmation unconditional.
- Severity: wrong result (false confirmation).
- Needs Fusion: run `sketch.repair` from the Text Commands panel on a defective and on a clean sketch and record what it returns; then show that string (as sketchunderconstrained does) or gate the message.

### 7. Assembly Statistics and Bottom-Up Update: precondition message followed by a traceback box -- FIXED a5bf98a, #14 (refrences guarded too)
- Where: assemblystats/entry.py:77-80 registers execute BEFORE the checks at :91-97, which `return` without `abort_before_dialog()`; no inputs exist so Fusion auto-executes and :105 does `design.rootComponent` on None. bottomupupdate/entry.py:120-128 / :139-146 same shape; execute re-checks design (second "No active design" box) and on the no-references / unsaved paths reaches :1087 `inputs.itemById(SKIP_STANDARD_ID).value` -> AttributeError -> "Failed: Traceback..." box.
- Scenario: a drawing is active, or the design is unsaved -> the intended message, then a Python traceback dialog. Assembly Statistics on an unsaved design shows "Please save" and then the stats anyway.
- Severity: wrong result / ugly. (relateddata was also accused: NOT A BUG -- it wires execute only after the inputs exist, docs/arch/Related Data.md:30; worth a comment because moving the registration would silently break it.)
- Fix: `abort_before_dialog(CMD_ID, CMD_NAME, ...)` before each return, `consume_abort` at the top of execute, `clear_abort` in destroy -- exactly changecyclecolor/entry.py:333-348. Low risk; the flag helper is unit-tested.
- Test: extend test_command_abort.py -- any commandCreated handler that registers .execute and returns before the first add*Input must call abort_before_dialog in that branch.

## C. Confirmed, silent no-op

### 8. Favorites: navigate and Add Favorite do nothing from the start screen (rule 1) -- FIXED b976bb9, #16
- Where: commands/favorites/entry.py:353-369 `_created` registers an `_execute` that runs `Dashboard.ShowInLocation`; :380-390 Add registers `_add_favorite_execute` whose "No active document found" box is dead code. Dropdown is on the QAT (:111,141), live on the start screen.
- Scenario: start screen -> Favorites -> click a favorite -> nothing. Navigation from the start screen is the primary use case.
- Fix: do the work in `_created` (pattern openrecent/entry.py:349-378, 8a676af); Add likewise; register no execute. Edit Favorites has inputs and is fine.
- Needs Fusion (low risk): confirm `Dashboard.ShowInLocation` is legal inside commandCreated (Open Recent already opens documents from there).
- Doc fallout: docs/arch/architecture.md:215-217 says favorites "operate on the active document, so the no-document case cannot arise" -- wrong; and it cites a `test_no_execute_handler_is_registered` in tests/test_exportsysml_entry.py that does not exist.

### 9. Eight QAT / QATRight commands are silent with no document open -- FIXED b976bb9, #16 (three native-command launches need a Fusion check, both channels)
- shareDocument, shareSettings, projectInvite, projectMembers, OpenDesktop, OpenInTeam (QATRight share flyout), refmanager, getandupdate (QAT; both ship disabled). All input-less, all do their work in execute (line refs in the verifier report: e.g. shareDocument :104, shareSettings :101, refmanager :85, getandupdate :82).
- Scenario: no document -> click -> commandCreated logs, execute never fires -> nothing, and the intended "save first" message never appears. With a document open they work.
- Severity: silent no-op; arguably benign for Share (nothing to share) but it is the rule-1 shape.
- Fix: move the body into command_created, register no execute (pattern closealldocuments, scriptsmanager). Caveat: refmanager / getandupdate / shareSettings call `CommandDefinition.execute()` on a native command from inside a handler -- needs a Fusion run to prove it still launches from commandCreated.
- Needs Fusion: is the QATRight Share flyout clickable on the start screen? (.debug on, look for "Command Created Event" with no "Execute Event".)
- Test: KNOWN_EXECUTE_ONLY_INPUTLESS allowlist in test_command_contract.py asserted for equality (today: these eight + favorites, autosave, exportbomcsv, exportmermaid).

### 10. Toggle Data leaks its command definition on stop() -- FIXED 395494d, #17
- Where: commands/datatoggle/entry.py:88-90 `if not navBarBtnCmdDef: navBarBtnCmdDef.deleteMe()` (inverted; the control guard three lines above is the correct shape).
- Scenario: normal stop -> definition never deleted -> next start hits a duplicate ID; if the definition were already gone -> None.deleteMe() -> AttributeError out of stop().
- Fix: drop the `not`. Zero risk. Only instance repo-wide.
- Test: AST -- `if not X:` whose body calls `X.deleteMe()`.

### 11. time.sleep on the UI thread (rule 2) -- FIXED f362667, #18 (installer backoff kept, deliberate)
- pn_cache.py:189-190 `adsk.doEvents(); time.sleep(0.15)` in a 15 s deadline loop, reached from execute in Assign Part Numbers and Assign Drawing Number -> UI stalls in 150 ms slices; the upload pipeline gets 1/5 of the pumps it would get from pump_events_for (the f0ff1af failure mode).
- pn_cache.py:321 `time.sleep(backoff)` 0.5 s then 1.0 s with NO pumping -> hard freeze per failed commit.
- refrences/entry.py:305-309 doEvents + sleep(0.05) inside command_created; lessons.md calls this "fine"; replacing it is trivial and shrinks the allowlist.
- teamaddins/installer.py:268 -- KEEP: sleeps only after rmtree raises, waiting on another process's file lock; pumping mid folder-swap invites re-entrancy for no gain. Record as deliberate.
- Fix: `ptutil.pump_events_for(...)` is a drop-in for the first three (same bound, same exit condition); then KNOWN_TIME_SLEEP_SITES = {installer: 1}.
- Needs Fusion: one Assign Part Numbers run to confirm the upload still completes under denser pumping.

## D. Confirmed, cosmetic

### 12. Timeline Compute Report: invalid HTML and a button that ignores its anchor -- FIXED 5bc7572, #19 (anchor id needs a Fusion check)
- (a) timelinecompute/entry.py:618-622 writes `_get_html_css()` (starts `<style>`) BEFORE `_get_html_header()` (starts `<!DOCTYPE html>`) -> quirks mode; browsers tolerate it. Fix: emit the CSS inside <head>.
- (b) :178 `CMD_AFTER = "InterferenceCheckCommand"` never passed; :217 `addCommand(cmd_def, "", True)` -> button at the end of the Inspect panel. Fix: `addCommand(cmd_def, CMD_AFTER, False)` with a fallback to "" if the ID does not resolve. Needs Fusion to confirm the control ID on the current build.
- Test: AST -- every `CMD_AFTER` constant is referenced.

### 13. Sketch Under-constrained dialogs are titled "PTPM_sketchunderconstrain" -- FIXED 5bc7572, #20
- Where: sketchunderconstrained/entry.py:121,130,133 pass CMD_ID as the messageBox title. sketchfix already uses CMD_NAME.
- Fix: CMD_ID -> CMD_NAME. Test: AST -- messageBox second arg is never CMD_ID.

### 14. Assign Drawing Number shows a dead example.com "setup guide" link -- FIXED 5bc7572, #20
- Where: assigndrawingnumber/entry.py:86 `DRAWING_NUMBER_SETUP_URL = "https://example.com/drawing-number-setup"`, rendered by `_missing_custom_property_html` :508-524 and shown via the deferred error in command_destroy when the hub lacks the "Drawing Number" custom property.
- Fix: point at the published guide or drop the sentence. Needs Fusion only to see whether messageBox renders the <a> markup or raw tags.
- Test: `"example.com" not in` source scan.

### 15. Assign Part Numbers labels the Assembly intent "Assembly Palette" -- FIXED 5bc7572, #20
- Where: assignpartnumbers/entry.py:245-250 `schemes.INTENT_ASSEMBLY: "Assembly Palette"`, shown in the read-only "Design intent" box.
- Fix: "Assembly Intent"; optionally move the label dict into partnumber_shared/schemes.py and test it.

### 16. Change Share Settings anchors on a control that starts three commands later -- FIXED b976bb9, #21
- Where: shareSettings/entry.py:67 `addCommand(cmd_def, "PTSHD_projectInvite", False)`; registry order (command_registry.py:141-146) starts projectInvite after shareSettings, so the anchor is unresolved and Fusion appends. Resulting order still satisfies every pairwise intent, so users see nothing wrong -- but every anchor in this block dies whenever the user disables the anchor command in Preferences.
- Fix: all six share commands `addCommand(cmd_def, "", False)` and let registry order be the flyout order (shareDocument already does). Verify order once in Fusion.
- Test: a positionID literal in module M must name a CMD_ID whose module PRECEDES M in iter_commands() (fails today on shareSettings).

## E. Confirmed, hygiene / latent

### 17. Delete-if-empty branches on Fusion's own panels and tabs in stop() (rule 10)
- Where: sketchfix/entry.py:87-92, sketchunderconstrained/entry.py:87-92 (SketchTab / SketchModifyPanel; also :75 raises if the panel is absent, so stop() is not idempotent), timelinecompute/entry.py:249-254 (SolidTab / InspectPanel), insertSTEP/entry.py:99-103 (AssemblyTab, SolidTab -- and start() :70-79 CREATES panels under Fusion's IDs if missing, equally wrong), plus two the reviewers missed: hideobjects/entry.py:93-96 (ToolsTab / UtilityPanel) and commands/_ui_bootstrap.py:109-110 (built-in Tools tab).
- Reachability: a built-in panel's controls.count includes Fusion's own controls, so 0 never happens today. Catastrophic if a future build ever emptied one (3b92f3f).
- Fix: delete the branches (six files), drop the add() fallbacks in insertSTEP.start(), add a None guard in sketchfix/sketchunderconstrained. No Fusion run needed to remove unreachable code; a reload cycle is the honest check.
- Test: AST -- `deleteMe()` on a receiver bound from `itemById(<literal>)` where the literal does not start with PT_.

### 18. Three CMD_IDs contain a space and depend on the install-folder name (rule 9)
- Where: confighub/entry.py:22, configteamaddins/entry.py:34, relateddata/entry.py:33 build `f"{config.COMPANY_NAME}_{config.ADDIN_NAME}_..."` -> "IMA LLC_PowerTools_configHub"; anchors duplicated in preferences/entry.py:53,56-57 and teamaddins/entry.py:62. config.py:529-541 already sanitises the space for the palette IDs but not these.
- Evidence: nothing in the repo shows Fusion rejects or logs a SPACE (6789216 was a hyphen); the IDs have shipped and work via itemById().execute(). Needs Fusion: grep the app log for "configHub".
- Split verdict: confighub and configteamaddins have NO toolbar control (launched only from Preferences) -> not pinnable -> rename to PT_configHub / PT_configTeamAddins is FREE (update the two anchors, shrink KNOWN_NONLITERAL_CMD_IDS to {"relateddata"}, three arch-note ID rows). relateddata is a promoted button on the Create panel -> renaming orphans pins; either accept the ID or accept the orphaning with a release note. There is no free middle.
- Folder-name coupling: a "PowerTools-main" checkout would put a hyphen in all three plus the five palette IDs -- moot in practice because Fusion only loads <folder>/<folder>.py and the release zip nests under PowerTools/, but needless.

### 19. Stale docstrings that state falsehoods
- bottomupupdate/document_dag.py:12 "This is **not wired into the command**" -- it is the live path (entry.py:21, :160, :1165); also drop the "Prototype:" prefix and the "Drop-in comparison" section.
- syncitempartnumber/logic.py:13 cites tests/test_syncitempartnumber_enablement.py -- does not exist; it is test_syncitempartnumber_logic.py.
- NOT bugs: changecyclecolor "RiverRubicon" is a real Fusion environment file (fusion_install.py:30-40); `_intent_label` has no docstring (the wrong text is its return value, item 15).
- Test: every tests/test_*.py path mentioned in a docstring exists.

### 20. Palette timers not cancelled in stop() -- mostly NOT a bug
- dochistory/entry.py:378, :444, :1160 and assemblypalette/entry.py:1004, :1463 create Timers (0.1-0.35 s) without keeping a reference; matchunits and teamaddins keep and cancel theirs.
- stop() unregisters every custom event, and every receiving handler guards on palette/state -- EXCEPT dochistory `_LoadHistoryHandler.notify` :465-469, which calls `_open_palette(_gather_history())` unconditionally: a 100 ms window in which an unload/reload would re-open the palette with a cloud read. Low severity.
- Fix if wanted: module-level `_timers` list drained with .cancel() in stop() (matchunits pattern) + a palette-exists guard in _LoadHistoryHandler. A generation counter is over-engineering.

## F. Deferred refactors -- verifier's judgement

### 21. Split bottomupupdate.command_execute (~780 lines)
- Safe partial split exists: `_read_options(inputs) -> dataclass` (:1086-1157, pure) and `_open_run_log(...)` (:1196-1252, but the write_log_entry/emit closures capture its names and must move). Buys a unit test on option parsing and ~120 lines; does NOT reduce the risk that matters (the rule-3 pumped loop :1314-1613). "Leave it" is defensible. If touched, nothing inside the for-loop, and one Fusion run on a small assembly.

### 22. Flatten Surface: judge the cut on LSCM, run ARAP once (2.3x on tubes)
- NOT without pinning first. The flip set is "annular, non-developable, moderately strained" islands (cone frustum open both ends, curved collar, a bulged washer) -- exactly what the current fixtures (tube, washer, sphere cap, cylinder patch, flat patch) do not cover. Add those fixtures, assert stats.seams_cut with today's code, then apply and see what moves. Compromise that preserves both gates: LSCM-only on both, ARAP only on the winner when |after - before| exceeds a margin, else today's double-ARAP. Pure Python; no Fusion run for correctness.

## Not bugs (closed)
- relateddata early return without abort (execute wired after inputs; deliberate).
- changecyclecolor "RiverRubicon" docstring (real file).
- assignpartnumbers `_intent_label` docstring (none exists).
- teamaddins/installer.py rmtree backoff sleep (off the happy path, cannot be pumped away).
- Palette timers in general (see 20 for the one small hole).

## G. Reported by the owner during branch testing

### 23. Export SysML failed to load on Windows pre-production -- FIXED d9c2c2c, #15
- `AttributeError: JointTypes has no attribute 'InferredJointType'` at import,
  from the module-level joint-type table. Pre-existing since 3c89be7c
  (2026-09-09), unchanged on main; the pre-production binding lacks a member
  the reference lists. Table now built by name with getattr and skips missing
  members; tests cover both enum shapes and a reload. Verify on g16win.local
  pre-production, where it failed.

## H. Found while fixing, not fixed (owner decides)

### 24. Assign Part Numbers / Assign Drawing Number do not re-acquire `doc` / `target.component` after the pumped upload wait -- FIXED, #26 (doc_identity.py)
- Surfaced by C11 (#18): `commit_assignments` pumps (it always did, via doEvents; now via pump_events_for), and the callers in assignpartnumbers/entry.py ~:553-585 and assigndrawingnumber/entry.py ~:271 stamp the handles they held before the wait without an isValid check (rule 3 shape). Pre-existing; the C11 change raises pump frequency but does not add a new exposure class. Fix would be a re-acquire + isValid check before the stamp. Not acted on.

### 25. Timeline Compute Report: `<title>` interpolates the raw document name -- FIXED df0cfcd, #24
- timelinecompute/entry.py ~:441 -- the `<h1>` on the next line uses `_escape_html(document_name)`, the `<title>` does not; a name with `<` or `&` yields malformed title markup. Surfaced by D12 (#19). One-line fix; not acted on.

### 26. Sketch Under-constrained shows messageBox at add-in start-up -- FIXED df0cfcd, #24 (logs now; command kept, Sketch Repair removed under #22)
- sketchunderconstrained/entry.py ~:53,59 -- `ui.messageBox(f"{TAB_ID} tab not found")` in start(), with no title; every other command logs via ptutil.log there. Surfaced by D13 (#20). Not acted on (and the owner intends to remove Sketch Repair, its sibling -- decide both together).

### 27. Autosave, Export BOM as CSV, Export Mermaid Diagram: same rule-1 bug as #16, on the QAT File dropdown -- #25; OWNER WILL FIX ON THE MAC (guarded commandCreated). PILOT 4a689c2 REVERTED: launching the native AutoSaveFilesCommand from commandCreated with NO document open crashed Fusion (owner, 2026-09-30). CER stack (owner's crash zip): QTimer -> ExecuteCommandTask -> CommandMgr -> AutoSaveCmd::onExecute -> AssetSession::documentSession() null-deref, no Python/API frame -- the launch was QUEUED; the location was irrelevant. Fusion's AutoSave command crashes with no document from any caller; the old execute-based code was safe only because execute never fired. Rule: guard the native command's precondition before CommandDefinition.execute(). Export BOM / Export Mermaid are pure Python and can still be converted, but with a `ptutil.is_user_document(app.activeDocument)` guard first. CONSEQUENCE for #16: Change Share Settings and Get and Update launch native commands from commandCreated behind an isSaved() guard -- they do not launch with no document, but the with-document case is unverified and must be tested before merge.
- Surfaced by C9 (#16): all three sit in the File dropdown (live on the start screen), build no inputs, and keep their activeProduct guard in execute -- silent no-op with no document. Pinned in KNOWN_EXECUTE_ONLY_INPUTLESS with that reason. Same fix as #16 (work in commandCreated). Not acted on.

### 28. Get a Share Link / Change Share Settings read a native command's controlDefinition before the isSaved guard -- FIXED, #27
- `ui.commandDefinitions.itemById("SimpleSharingPublicLinkCommand").controlDefinition` would raise AttributeError if that native command ever went missing. Pre-existing; surfaced by C9. Not acted on.

### 29. FIXED df0cfcd, #24 -- Six share commands keep the template comment "This defines the contents of the command dialog" above command_created
- Cosmetic; surfaced by C9. Not acted on.

### 30. Preferences shows Change Cycle Color twice -- FIXED b39fc2d, #28 (componentwarn made inline too)
- Reported by the owner 2026-09-30. `commands/preferences/resources/html/app.js` `CMD_SECTIONS.changecyclecolor` has no `inline: true`, so its "show in context menu" toggle renders as a top-level section while the command also has its row in the Commands list. `docopen` and `matchunits` were made `inline` for exactly this reason; `componentwarn` has the same non-inline shape and will double up once enabled. Fix: `inline: true` on both blocks. Not acted on.

### 31. Preferences shows Export SysML with a bare key and no description
- Reported by the owner 2026-09-30 (macOS). The row's name and summary come from `_module_for(key)`, which imports the command lazily and returns None on ANY exception, degrading the row to the module key and "". So the row is a symptom: `commands/exportsysml/entry.py` fails to import in that Fusion. The same failure at start-up would print an "===== Error =====" block for exportsysml in Text Commands -- likely the "error on mac". CAUSE (log received): the same `JointTypes.InferredJointType` AttributeError as #15, at the OLD line 79 -- the Mac checkout was still on the pre-fix file; origin/council-review carries the fix (d9c2c2c). Not a code issue; pull + restart the add-in on the Mac. The Preferences row repairs itself once the module imports.

### 32. Open Recent: `_rebuild_menu` adds a command definition whose id already exists -- FIXED, #29 (menu_plan.py, positional reuse)
- From the owner's crash-report app log (macOS pre-production, 2026-09-30 16:49:51, in the session BEFORE the branch was pulled -- pre-existing, not a council change): `_on_document_event -> _rebuild_menu -> ui.commandDefinitions.addButtonDefinition(cmd_id, ...)` raised `RuntimeError: 3 : a command definition with that id already exists`; caught by handle_error, logged, menu rebuild aborted for that event. Likely a stale per-item definition surviving a previous rebuild (delete-before-add missing, or a rebuild racing a document event). Not acted on.

### 33. Get a Share Link reads `app.activeDocument.designDataFile` in its not-allowed branch -- FIXED, #30 (dataFile: any saved document type)
- Surfaced by item 28 (#27): behind isSaved() a saved document has a dataFile, but `designDataFile` can be None for non-design documents (drawings), so the "sharing not allowed" fallback could raise there. Pre-existing. Not acted on.

### 34. Assign Drawing Number: "Active document is no longer a drawing." is never shown -- FIXED, #31
- Surfaced by item 24 (#26): assigndrawingnumber/entry.py ~:272-273 sets `deferred_error = ...` then `return`s before the stash that command_destroy reads, so the message is dropped. Pre-existing; the new abort path uses `raise DocumentChanged` instead. One-line fix. Not acted on.

### 35. `_component_token` duplicates the private `intent._safe_token` -- FIXED, #32 (intent.component_token)
- Surfaced by item 24: a 4-line copy in assignpartnumbers/entry.py because intent.py was out of scope. Promote to a public intent helper. Cosmetic. Not acted on.

### 36. Favorites uses the same delete-then-addButtonDefinition pattern as the Open Recent clash (item 32) -- FIXED, #34 (shared commands/_menu_plan.py; NOTE behaviour change: dropdown capped at 100 entries, Edit dialog shows all)
- Surfaced by item 32 (#29): favorites/entry.py rebuilds `PTAT_fav_{i}` definitions by delete-then-add and navigates from commandCreated; if a navigate ever triggers a hub-change rebuild while that item's command is in flight, `deleteMe()` fails silently and the re-add raises "already exists", same as Open Recent. Latent. Fix would be the menu_plan.py positional-reuse pattern. Not acted on.

### 37. tests/test_openrecent_menu.py and tests/test_favorites_menu.py duplicate ~70 lines of Fusion fakes
- Surfaced by item 36 (#34). A shared tests/_menu_fakes.py would remove it. Test-only hygiene. Not acted on.
