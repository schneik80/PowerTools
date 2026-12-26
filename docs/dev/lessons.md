# Lessons ledger

Mistakes this codebase has already paid for, distilled from the commit history
so they are not paid for twice. Each entry is **the rule**, then the symptom,
the cause, the fix, and the commit(s) that carry the full story
(`git show <hash>` is the primary source). AI agents read the short form in
[`AGENTS.md`](../../AGENTS.md) and the path-scoped `.claude/rules/*.md`; this
file is the long form both link to.

**How to add an entry.** One entry per corrected mistake, in the theme it
belongs to. Lead with a rule that stands on its own, cite the commit, and keep
the symptom concrete (what it looked like from the outside). If the rule
changes how commands are written, also add it to
[`architecture.md`](../arch/architecture.md).

---

## Contents

- [Command lifecycle](#command-lifecycle)
- [Events, threads, native crashes](#events-threads-native-crashes)
- [Dialogs, selections, custom graphics](#dialogs-selections-custom-graphics)
- [Data, cloud, identifiers](#data-cloud-identifiers)
- [UI placement](#ui-placement)
- [HTML palettes](#html-palettes)
- [Python and portability](#python-and-portability)
- [Tooling, CI, docs, release](#tooling-ci-docs-release)
- [Security hardening already in place](#security-hardening-already-in-place)
- [Process lessons](#process-lessons)

---

## Command lifecycle

**A command with no `CommandInputs` does its work in `commandCreated`, because
`execute` never fires when no document is open.** Symptom: the Preferences
entry in the File menu was present and enabled on the start screen, clicking it
did nothing, and 858 KB of DEBUG log held no trace -- nothing raised, so
`handle_error` had nothing to log. Cause: Fusion runs commands through a
document-scoped pipeline; `commandCreated` fires, the command terminates before
`execute`. Fix: act from `commandCreated` like `closealldocuments`,
`datatoggle`, `scriptsmanager` already did; documented under *Command execution
model* in `architecture.md`. Open Recent's flyout items had the same bug and
were moved to `commandCreated` in `8a676af`. Favorites' navigate items and its
Add button (`commands/favorites/entry.py`), found in the 2026-09-30
documentation review, were fixed the same way together with the eight
input-less QAT/QATRight launchers under issue #16. -- `f18b911`, `11cfc51`,
`8a676af`

**`CommandDefinition.execute()` runs a native command with no precondition
check; guard the precondition yourself, wherever you call it from.** Local
Recovery Save was moved to `commandCreated` as the pilot for the File-dropdown
commands (#25) and, from the start screen with no document open, crashed
Fusion (2706.0.97 pre-production, macOS, 2026-09-30). The CER stack settles
the mechanism: the crashed thread is QTimer -> `ExecuteCommandTask` ->
`CommandMgr::executeCommand` -> `Nu::Commands::AutoSaveCmd::onExecute` ->
`AssetSession::documentSession()` null dereference, straight down to `main`,
with **no Python or API frame anywhere** -- our call only queued a task and had
long returned. So the launch location was irrelevant: Fusion's own AutoSave
command dereferences the document session unconditionally, and the API lets
you execute it with none. The old `execute`-based code was only safe by
accident (rule 1: `execute` never fired without a document). The rule that
follows: before any `CommandDefinition.execute()` or `executeTextCommand` of a
native command, check its precondition with `ptutil.require_document()`
(which runs `is_user_document` first) and return if it fails. `scriptsmanager`
is fine because its command needs nothing. Change Share Settings and Get and
Update (#16) sit behind `require_document(..., saved=True)`. Local Recovery
Save, Export BOM and Export Mermaid run from `commandCreated` behind that
guard. Verified 2026-10-01 on `ADSKMVG91G2F5W` (macOS) and `g16win.local`
(Windows), production and pre-production: the File-dropdown commands from the start screen show
the message and do not crash, and Change Share Settings, Get and Update and
Assign Drawing Number behave with a document open. -- #25, `f269420`

**One precondition gate, one sentence: `ptutil.require_document()`.** By
2026-10-01 some 35 command entry points checked "is there a design / a saved
document" by hand, with at least nine wordings ("A Fusion 3D Design must be
active", "No active Fusion design", "A Design Must be Active.", "needs an open
design", the `isSaved()` "Please Save" box ...) and three different checks.
Two were wrong on the start screen, where #16 and #25 put the checks:
Refresh read `app.activeDocument.dataFile` unguarded (AttributeError instead
of a message) and Link Global Parameters' `getattr(doc, "isSaved", True)`
passed with no document at all. `require_document(cmd_name, kind, saved)`
returns the `Document` / `Design` / `Drawing` or shows
`<Command> needs a <kind> open. Open or create a <kind>, then retry.` (a
drawing is only "opened"; unsaved gets `needs a saved <kind>`); `isSaved()`
is gone. A command with its own lookup (Match Units finds the design in any
workspace) uses `document_required_message()` for the text only.
`test_command_contract.py::test_no_handwritten_document_precondition_messages`
fails on a new hand-written variant. Checks inside a running batch are not
preconditions and keep reporting through the batch's own log.

**Never call `args.command.doExecute()` from `commandCreated`.** It runs inside
`CommandDefinition::createCommand`, so `doExecute(True)` *or* `doExecute(False)`
re-enters the command manager on a half-constructed command and segfaults
Fusion (CER stack in `Xl::APICommandDefinitionImpl::doOnCreateCommand`; the
debug log stops at "Command Created Event"). Seven commands did this on their
unhappy paths -- Version Diff on an unsaved document, Round Sketch Dimensions
with no sketch, Change Cycle Color with nothing selected. To bail out before a
dialog: `commands/_command_abort.abort_before_dialog()`, add no inputs, return;
`Command.isAutoExecute` (default true) ends the command. Because Fusion then
auto-executes the input-less command, `command_execute` still fires, so
`consume_abort()` first -- and `clear_abort()` in `command_destroy` so the flag
lives exactly one invocation (a flag left set silently disables the next
legitimate run). Defer the explanation dialog to destroy; no modal inside the
create callback. Module globals that outlive an invocation must be scrubbed on
abort too. `tests/test_command_abort.py::test_no_command_created_calls_do_execute`
is an AST guard over the whole `commands/` tree. -- `14871d7`, `a90be46`,
`5bae0e3`

**Never close a *visible* document inside a command-related event.** The API
does not support it; the command must finish before a transaction opens. Close
All Documents therefore runs entirely from `commandCreated`, re-checks
`Document.isValid` before each close and pumps events for 0.25 s after it.
Never-saved documents are closed with `close(True)` so Fusion can collect a
name; `doc.save()` cannot write them. -- `11cfc51`

The *invisible* open + close (`documents.open(df, False)` then `close(False)`)
is a different animal. `tools/fusion_probes/close_in_execute_probe.py` ran it
inside `execute`, inside `commandCreated`, deferred through a Timer -> custom
event, and deferred + pumped + re-acquired, on build 2706.0.97 on macOS
(`ADSKMVG91G2F5W`) and Windows (`g16win.local`), production and
pre-production, 2026-09-30: every placement passed with the parent document
still `isValid`. Assign Drawing Number (`_sync_drawing_number_to_source_design`),
Global Parameters and Link Global Parameters therefore keep their invisible
open + close as a dated, explicit exemption pinned by
`tests/test_command_contract.py::KNOWN_CLOSE_IN_EXECUTE_SITES`; the guard
shrinks if they are ever restructured. Version Diff opens its comparison
document **visibly** (`open(df, True)`) and closes it inside `execute` with no
pump, so it was probed separately: mode E (visible, no pump) and mode F
(visible, re-activate parent, pump 250 ms, close) both passed on the same
build, both platforms, both channels. Bottom-Up Update opens visibly and
closes inside its pumped `execute` loop and has done so in production for
years. So on 2706.0.97 neither the visible nor the invisible open + close
inside `execute` reproduces 11cfc51; that crash stays on the record as the
reason Close All Documents runs from `commandCreated`, and the guard keeps
every site listed so a regression on a future build has a short suspect list.
Version Diff's disabled default is a product decision, no longer a safety one.
What the probe *did* show is that the open fires `documentOpened` into every
other command -- see "Document events fire for documents that are not the
user's" below. -- #10

**`CommandDefinition.deleteMe()` fails silently on a definition whose command
is in flight; never delete-then-add a per-item definition, reuse it in
place.** Open Recent rebuilt its flyout by deleting every item definition and
adding them again. Opening a document *from the flyout itself* fires
`documentActivated` synchronously inside that item's `commandCreated`; the
rebuild then tried to delete the very definition that was running, `deleteMe()`
returned False without raising (the reference says "will fail", not "throws"),
and `addButtonDefinition` raised "a command definition with that id already
exists" -- caught, logged, menu left half-built. A second defect compounded
it: the "unchanged, skip" signature was stored *before* the build, so the next
identical event froze the damage. Now the shared, adsk-free
`commands/_menu_plan.py` owns the id range (`MenuSlots.plan_menu`),
definitions are positional and reused (`name`/`tooltip`/`toolClipFilename` are
writable), `_remove_item` re-queries instead of trusting the bool and parks
refusals in `_leftover_ids` (which disables the fast path), and the signature
is stored only after completion; one `commandCreated` handler per definition
reads the slot's current target at click time. Favorites had the same
delete-then-add shape with the same trigger (a navigation that lands in another
hub fires `documentActivated` inside the item's own command) and now shares
`_menu_plan` and the four moves; `tests/test_favorites_menu.py` drives the
in-flight hub switch. -- #29, #34

**A control placed in `start()` may silently not exist; retry from
`documentActivated`.** Symptom: Preferences unreachable for a whole session when
Fusion started with no document (QAT not resolvable at load) -- a soft lockout,
since the palette is the only way to re-enable a disabled command. Fix:
idempotent `_ensure_control()` plus a `documentActivated` handler that retries
and short-circuits on a flag (unhooking a handler from inside its own dispatch
is not worth the risk). This is a *different* failure from the `execute` one
above; tell them apart with the DEBUG dump `Open Recent: File dropdown control
IDs = [...]`. -- `2afdbe1`

**`start()`/`stop()` are idempotent and a control lives in one tab.** Related
Data appeared twice in the ribbon: registered into SOLID and ASSEMBLE, and stale
controls from an unclean reload accumulated. -- `3b92f3f`

**Import commands lazily so one broken module cannot take the add-in down.**
`commands/__init__.py` used to eager-import every command; now
`load_command(key)` imports on demand, gated by the registry and preferences.
-- `1feb976`

**Command folders live directly under `commands/`.** `inferconstraints` was
nested under `commands/globalParameters/`, `from .inferconstraints import entry`
failed, and the whole add-in did not load. -- `14abc78`

**Constants are read by exact name: `CMD_Description`, not `CMD_DESCRIPTION`.**
Two commands' descriptions "existed" but never appeared anywhere. Two others had
no constant at all, one carried a sibling's text verbatim. Descriptions come
from the user docs and stay ASCII (they are also tooltips). -- `aa6802e`

---

## Events, threads, native crashes

**Never call `adsk.doEvents()` in a loop from inside a command event
handler.** It is a re-entrancy crash vector; the Infer Constraints progress
heartbeat did exactly that and Fusion crashed. A deferred `design.computeAll()`
health sweep also let over-constrained joints pile up and crashed the solver.
The stable pattern is incremental apply with a health check per relationship
and never a forced recompute. One `doEvents()` to repaint a busy indicator
before a read-only scan is the most that is safe. -- `ce4e768`, `76b9523`

**Never `time.sleep()` on the UI thread; use `ptutil.pump_events_for()`.**
Every poll loop pumped once then slept 0.5 s, freezing Fusion for the full
duration, repeatedly, and starving the upload pipeline of the events it needs
to progress. `pump_events_for(seconds)` pumps on a ~30 ms tick for the same
total time. Tested with a fake clock in `tests/test_pump_events.py`. -- `f0ff1af`

**A handle held across a pumped wait can be invalidated by background
data-model work and fault natively (no Python exception).** CER analysis:
`0xC0000005` in `NsDataModel10.dll`, `PLM360SaveCommand_Spawned`, dirty
document with *Needs Autosave: 1*. Mitigations in Bottom-Up Update: suspend
`isAutomaticVersioningEnabled` / `isAutomaticSaveOnCloseEnabled` for the run
and restore in every exit path; re-acquire `app.activeDocument` after the
pumped upload wait and close only if `dataFile.id` matches; pump ~0.25 s so
the close drains before the next open; re-acquire the `Design` after a pumped
`computeAll`. Property names were verified against the API reference, not
guessed. -- `a1d22e1`

**Never call `ui.terminateActiveCommand()` from inside a command event, and
never treat `ui.activeCommand` as an idle signal there.** While `execute` runs,
*your own command* is the active command, so an idle check written as
`activeCommand in ("", "SelectCommand")` never passes. Bottom-Up Update's first
"Update Contexts" attempt polled it for a fired `EIPContextsUpdateCmd`, read
back `PTAT_bottomupupdate`, waited out its 30 s timeout and then terminated
"the stuck command" -- which was itself. CER stack: `CommitCmd::onExecute` ->
`CommandBase::destroy` -> `commitOrAbortTransactionOnCommandEnd` ->
`commitTransaction` -> `applyStep` -> `fireOnExecute` re-entered our Python
`execute`, which called `document.save()`; the save spawned a command whose
`commandCreated` reached `Na::ConfigurationRulesController::commandCreated`,
which faulted calling `onStackingBehavior()` on the command that had just been
destroyed. The command stack is not yours to unwind from inside a handler. The
`assemblypalette` pattern that *does* read `activeCommand` is safe only because
it runs from a palette event, with no command of its own on the stack.
-- 2026-09-08 CER `f2141711.../1788887375081`

**`CommandDefinition.execute()` can silently do nothing, and a success line you
wrote yourself is not evidence it ran.** In the same run, `execute()` on
`EIPContextsUpdateCmd` returned without error for four documents and the helper
logged four context updates -- while Fusion's application log recorded no
`Workflow start: UpdateEIPContext` at all. The command had never started.
`app.executeTextCommand("Commands.Start EIPContextsUpdateCmd")` is the route
that does start it: the same log shows the workflow, its cloud round-trips and
`syncContextInfo` when it was driven that way from a standalone script. When a
command is fired for its side effects, find the line *Fusion* writes when it
runs and check the run against that, not against your own log.
-- 2026-09-08 CER `f2141711.../1788887375081`

**Reading the document model from an application event can abort Fusion's
background autosave thread.** Attempting to auto-refresh the Assembly Palette
galleries on `documentActivated` / `Opened` / `Closing` / `Closed` / `Saved`
took Fusion down on the second insert of a session. The CER dump aborts on
Fusion's own saver thread, with no Python, palette or CEF frame anywhere on the
stack:

```
Ns::_AutoSaveTask -> DocumentMgrImpl::backupToDisk -> _saveAssets
  -> SegmentSaver::save -> tbb -> BinaryBulkSaveVisitor::onVisit
  -> PassiveRefMetaType::doSave -> std::terminate -> abort
```

**Recognising it:** an *idle* `_AutoSaveTask` thread parked in
`condition_variable::wait_for` with **no abort frame** is the benign shape and
appears in unrelated dumps -- the `doSave -> std::terminate -> abort` chain is
the fault. The suspected mechanism is main-thread data-model reads
(`Document.documentReferences`, `Document.dataFile`) walking the document graph
while the background saver serialises it; `documentSaved` is the worst offender
because it fires precisely during a save. Never proven to the level of the
other entries here, but it was enough to park the work. Constraints for anyone
reviving it are in
[`docs/arch/Assembly Palette.md`](../arch/Assembly%20Palette.md). -- parked on
`feat/assemblyintent-gallery-autorefresh`

**Configured designs crash Fusion's own PIM data model on open; skip them and
drain events before each open.** Root cause pinned to `NsBaseCore10.dll`
during `PLM360OpenAttachmentCommand`, which Python cannot catch.
`DataFile.isConfiguration` / `isConfiguredDesign` classify before the open
(default: skip). -- `0a228c8`

**Fusion opens documents implicitly; snapshot what was open and sweep strays.**
Configuration members opened by `updateAllReferences` were never closed and
accumulated. `Documents.count` includes invisible documents (verified against
the reference). -- `20c0976`

**The Fusion Data API is main-thread only. A worker thread may call exactly
one thing: `app.fireCustomEvent`.** Team Add-ins defers its launch check with a
daemon `threading.Timer` whose body is one `fireCustomEvent`; `ptutil.log`
calls `Application.log` and is not thread-safe. -- `266e2c2`, `c440ad3`

**Starting a Fusion command from a palette HTML event needs a later
main-loop turn; firing a custom event inline is not enough.** Fusion
dispatches an inline custom event in the same turn, and the command that
starts is torn down when the HTML event finishes and the palette repaints. Use
`threading.Timer` -> `fireCustomEvent`. Three signals along the way cannot be
trusted: `controlDefinition.isEnabled` reads `False` for marking-menu commands
that start fine; `execute()` returns `True` whether or not the command appears;
`ui.activeCommand` does not update in the turn a command starts (pump first).
`fireCustomEvent` itself returns `False` on success. Written up in
[Insert and position a component from a palette](Insert%20and%20position%20a%20component%20from%20a%20palette.md).
-- `c440ad3`, `921e708`

**Futures have no completion event; poll from a timer-fired custom event, a
few per tick, with timeout and negative cache.** `adsk.core.Future` exposes
only `state`. Reference Manager (removed, #22) polled inline
behind a modal progress bar, which is fine; a palette being scrolled cannot. Assembly Palette resolves
thumbnails through `DataFile.thumbnail` this way, and the page requests them
lazily via `IntersectionObserver` so payloads scale with what is visible.
`FailedFutureState` is the documented "no thumbnail" answer, not a broken
mechanism -- the earlier belief that the cloud thumbnail "did not resolve
reliably" was wrong (`commands/refrences` had used it successfully all along).
-- `14f42ca`

**Document events fire for documents that are not the user's, at times you do
not control.** `app.documents.open(dataFile, False)` -- the invisible open
that Assign Drawing Number, Version Diff and Externalize use -- raises the
application-level `documentOpened` (and on some paths `documentActivated`)
event exactly like a user open. Every handler on those events then runs
against a document that is not active, is not visible, and may already be
closing: the probe log showed the event delivered *during* the caller's
`open()` on macOS, *after* its `close()` on Windows inside `execute`, and
*between* "before close" and "after close" on Windows when deferred -- i.e.
inside the `close()` call, the stale-handle shape rule 3 warns about. Show In
Location dutifully navigated the Data Panel to the sibling; Match Units ran
its units check on it. Every document-event handler therefore opens with
`ptutil.is_user_document(args.document)` -- `isValid`, `isVisible` and
`isActive` all true, each read defensively -- and returns otherwise. The two
`Document` properties are in the official reference; wrapper identity
(`args.document is app.activeDocument`) never matches across wrappers and is
not a substitute. -- #11

- **Setting `Joint.isFlipped` from the API corrupts Fusion's heap.** It is only
  accepted with the timeline marker before the joint, and a bare `rollTo(True)`,
  set, `moveToEnd()` loop crashed Fusion 2707.1.38 (`G16Win`, production) with
  `0xc0000374` on round 2, no add-in code involved (9 to 20 through the palette). The fault shows
  up later in an unrelated module, so the stack misleads: isolate by running one
  kind of edit at a time. Assembly Relationships shows the value read only.
- **`Timeline.item(i)` and `TimelineObject.index` cost time proportional to the
  whole timeline** (0.75 ms a call at 789 objects), so a loop over the timeline
  is quadratic. Read `Component.joints` and its siblings instead; they hold the
  same objects.
- **Rolling the timeline marker discards uncaptured component moves without a
  prompt.** Check `design.snapshots.hasPendingSnapshot` first and refuse.

---

## Dialogs, selections, custom graphics

**`ProgressDialog.show()` rejects `minimumValue == maximumValue`** with
`RuntimeError: 3 : invalid argument minimumValue or maximumValue`, and its
signature is `(title, message, minimumValue, maximumValue, delay)` -- not a
start value. Bottom-Up Update passed its resume index as the minimum, so an
interrupted run that had checkpointed every document (a crash during the root
save) came back with index == count, and the command could not be launched at
all until the temp log was deleted. The minimum is 0; `progressValue` carries
the resume point, and it is set after `show()` because `show()` reseats the
range. -- reported 2026-09-08, latent since `e62fd11`

**Custom graphics are created only in `executePreview`.** Fusion aborts the
preview transaction when the next preview fires, so graphics built from
`inputChanged` or a mouse handler flash and vanish with no error. Do not "fix"
it with `isValidResult = True` (that skips `execute`, where e.g. the clipboard
copy happens). For highlighting, prefer a limits-0,0 `SelectionCommandInput`;
for hover feedback, mutate colours in place instead of rebuilding.
`sketchcirclecenterpoint` shipped disabled for what looks like this same
reason. Full recipe: [Custom graphics that stay painted](Custom%20graphics%20that%20stay%20painted.md).
-- `b3bed5f`, `e6b3b39`

**`SelectionCommandInput` contents are not reliably readable from `execute`.**
`selection(i)` raised `RuntimeError: 3 : invalid argument index` although
`selectionCount` reported entries; Externalize was most exposed because it
defers work into a `CustomEvent` after the dialog closes. Capture with
`ptutil.capture_selections()` during `inputChanged`/`validateInputs`; the
entities (proxies included) stay valid, only the input's list does not.
-- `a91da41`

**Collections can be `None` instead of empty, and a stale result on screen is
worse than an error.** `SketchPoint.connectedEntities` returned `None` for some
points; the frontier expansion raised and the graph was never built -- but the
*previous* selection's length stayed on screen next to the new picks and read
as their answer. `_iter_collection()` absorbs `None` and raising accessors; a
failed rebuild now clears the dialog and says the geometry could not be read.
-- `c8c0382`

**A `TriadCommandInput` is hidden with `hideAll()`, not `isVisible`.** Setting
`isVisible = False` on the triad input leaves its manipulator drawn in the
viewport; `hideAll()` is what removes it, and the individual `is*Visible`
flags bring the parts back once there is a plane to place it on
(`commands/flattensurface/entry.py`, the `INPUT_TRIAD` setup).

**A `delete-if-empty` branch on a built-in panel or tab is dead code that
reads as a rule-10 violation.** `sketchunderconstrained`,
`timelinecompute` and `insertSTEP` (and `sketchfix`, removed in #22) end `stop()` with "delete the panel when its control count
is 0, then the tab when it has no panels" against Fusion's own
`SketchModifyPanel` / `InsertPanel`, which are never empty. The branch never
fires, but a reader (or an AST rule) cannot tell it from a real deletion;
remove such branches rather than documenting them. -- found in the
2026-09-30 documentation review, not yet fixed

**`SketchPoint.worldGeometry` returns the origin for some point types.** Go
through `sketch.sketchToModelSpace()` (see `measurepath/entry.py`,
`sketchcirclecenterpoint/entry.py`).

**Preview-driven edits must be idempotent.** Round Sketch Dimensions applies in
`executePreview`, reverts on Cancel and commits on OK. Length and angular
dimensions are rounded on separate increments; driven (reference) dimensions
and any expression that is not a plain number are skipped to preserve
parametric intent (`commands/roundsketchdimensions/entry.py`,
`rounding.is_plain_numeric_expression`). -- `e6b80ba`

**Do not stack heuristics on logic that has not been verified in Fusion.**
Infer Constraints accumulated a Revolute default, a three-mode redundancy
dropdown and timeline apply-ordering; all drifted from the known-good
behaviour and were reverted to the byte-identical pre-change logic, keeping
only the performance work. One "Smart" guard could structurally never fire
because upstream dedup removed the case it checked. -- `237e903`, `02dbaf5`,
`8984b8c`

**Real geometry processing lives in an `adsk`-free solver that takes and
returns plain tuples.** Flatten Surface's `flatten.py` (~2 000 lines: outline
cutting, curve fitting, crack stitching, strain reporting) imports no `adsk`;
`entry.py` converts to and from Fusion objects. That is what let the solver be
developed and tested (`tests/test_flattensurface_*.py`) without launching
Fusion. Worked example: [Flatten Surface solver](Flatten%20Surface%20solver.md)
and its [method background](Flatten%20Surface%20research.md). -- `b5946ea` ..
`490366e`

**Make the bug you fixed impossible by construction and brute-force the
invariant in tests.** Measure Path's three plausible-wrong-number bugs
(dropped end-segment length, Dijkstra trying one end only, kind-restricted walk
with a wrong-kind seed) are pinned by tests that check *Length == sum of the
Segments rows* over every combination. -- `b3bed5f`

---

## Data, cloud, identifiers

**A wedged `DataFileFuture` never leaves `UploadProcessing`, and nothing in the
API can rescue you from it.** `Component.saveCopyAs` hands back a future with
exactly two members, `dataFile` and `uploadState` -- there is no abort. An
Externalize run of 75 components wedged on component 34 and was still spinning
430s later: Fusion was healthy (its MCP server on `:27182` still answered, so
the `adsk.doEvents()` pump was live), the upload simply never advanced. Three
things had to line up to make it unrecoverable, and all three are easy to
reproduce elsewhere:

- `_save_to_cloud`'s poll loop had **no timeout**. It is a fork of
  `ptutil.upload_utils._wait_via_upload_state` -- justified, because the shared
  helper's `pump_events_for()` between polls is exactly what keeps this
  pipeline from draining -- but the fork dropped the original's
  `DEFAULT_UPLOAD_TIMEOUT_SECONDS = 300`. **When you fork a wait loop to change
  its pumping, keep its bound.** The bound is the safety property; the pumping
  is the optimisation.
- The `cancel_check` parameter was **dead code**: the only caller passed a
  `no_cancel()` that returns `False`. A cancel hook nothing can ever trip reads
  as safety in review and provides none.
- The run deliberately used the status-bar `ui.progressBar` instead of
  `ProgressDialog`. `ProgressBar` has **no cancel affordance at all** -- only
  `ProgressDialog` has `wasCancelled`. Choosing the non-modal widget silently
  removed the user's last exit, and because the loop runs in a `CustomEvent`
  handler there was no command to terminate either. Force-quit was the only way
  out.

Fix: bound the spin (`UPLOAD_TIMEOUT_SECONDS`), and add a run-level breaker
(`MAX_CONSECUTIVE_UPLOAD_FAILURES`) because a wedged pipeline stays wedged --
without it the remaining 41 components each burn the full timeout and one hang
becomes a 3.5-hour one. The per-upload timeout needed no new recovery path: the
existing "upload failed -- skipping" branch already does the right thing, and
since no CHECKPOINT is written for a skipped component, resume retries it.
-- `commands/externalize/entry.py`, `docs/arch/Externalize.md`

**Verify a hang fix by reproducing the hang.** The first regression test for
this passed against the *buggy* code -- it was tripping a `TypeError` from the
changed signature, not the infinite loop. A test for an unbounded loop has to be
shown to actually not terminate before the fix (`timeout 15 ...; exit 124`) and
to terminate after it.

**`DataFile.parentProject` raises `InternalValidationError : res` for a
document outside the Data Panel's active hub.** Document Information died on
its first hub read for a saved, fully loaded design (ADSKMVG91G2F5W, macOS,
production 2707.1.23, 2026-12-03): the file lived in one hub, the Data Panel
showed another. `DataFolder.parentProject` raised the same and
`DataFolder.isRoot` raised `: group`, while `id`/`name` of the file and folder
read. After `app.data.dataHubs` and each hub's `dataProjects` had been
enumerated, the *folder's* `parentProject` and `isRoot` resolved;
`DataFile.parentProject` still raised. Read location values one at a time, go
through the folder when the file fails, prime the hubs' project lists before
giving up, and show "unavailable" rather than substituting the active hub or
project. Do not walk every project's folders to look for a match: that probe
blocked Fusion's main thread for minutes. -- `commands/docinfo/location.py`

**`app.data.activeProject` raises `InternalValidationError('id.size()')` when
the Data Panel has no project in context.** Because a raise inside a palette's
`incomingFromHTML` handler is swallowed by DEBUG-gated `handle_error`, this
surfaced as "nothing happens". Resolve through
`cache_utils.get_active_project()` / `resolve_target_folder()`; the assembly
palettes show a *no target project* banner with a Re-check button (Fusion has
no active-project-changed event). -- `7535954`, `architecture.md`

**`DataFiles.count` and `DataFiles.item(i)` disagree, and an unguarded walk
over them turns a transient hiccup into a lost run.** `count` is a server-side
number; `item(i)` raises `RuntimeError: 2 : InternalValidationError : item` for
an index Fusion has not materialised, even though the index is inside
`range(count)`. Externalize walked the target folder that way to build its
"already in the cloud?" map, *before* the per-component `try/except`, so one bad
index reached the handler's outer catch and discarded a queued 42-component run
before any work started. Observed moments after 33 files landed in the folder; a
retry 43 seconds later worked. Prefer `DataFiles.asArray()` -- one native call,
no index arithmetic -- and guard each index in the fallback walk. The wider rule:
**when a cache or index is an optimisation rather than a correctness
requirement, its construction must not be able to fail the operation it is
speeding up.** Degrade to a smaller map and log what the degradation costs.
-- `_snapshot_folder_files`, `docs/arch/Externalize.md`

**Prefer Fusion's own on-disk recents over a home-grown cache, and never
assume an Autodesk path.** `<options root>/<userId>/<hubPrefix>_RecentsWithoutSearch_1.json`
is discovered, not assumed: several user directories coexist, stale ones look
identical, `Application.userId` can match a stale directory, so recency
outranks a user-id match. Validate a candidate by an 8 KB head read of
`qontextServer`. About 25 % of designs have an empty `docstruct` that Fusion
never backfills -- treat `""` as final. -- `6772f31`

**`Component.id` is not unique, even inside one design, and
`Occurrence.documentReference` raises for anything nested inside a referenced
subassembly.** A component copied from another inside a referenced document
carries the original's `id`: a live `Rear Hub ASSY R` has `CVD Pivot Pin` and
`CVD Drive Pin` sharing `012331ee-63d2-46b6-b607-e74d637af56e`, differing only
in `revisionId` and `partNumber`. Disambiguating by source document and version
does not help -- both come from the same document at the same version, and
`documentReference` throws `RuntimeError: 3 : Cannot get allDocumentReferences
of a non-top-level document` for exactly those nested occurrences, so a
`_read`-guarded suffix is empty where it is most needed. Export SysML recorded
16 nodes for 17 components and emitted a joint naming the wrong one. Key on
`id + name` and report the collision; `revisionId` separates them too but
changes on every edit, so it makes an unchanged design export differently each
run. -- `commands/exportsysml/entry.py::key_for`, `arch/Export SysML.md`

**`addByInsert` returns `None` on failure rather than raising** -- most often
when the DataFile lives in another project. It used to read as success and hid
the document from both galleries. -- `6772f31`

**Fusion hands back a fresh `Document` wrapper on every API call, so `id()` and
`is` cannot identify a document across two calls -- compare `dataFile.id`.**
`app.activeDocument` and `Documents.item(i)` wrap the *same* native document in
*different* Python objects. Assembly Palette's Open gallery excluded the active
document with `if id(doc) == id(app.activeDocument)`, which therefore never
fired: the document being assembled into was offered as an insert target, and
clicking it hit the `addByInsert` -> `None` path above and reported the wrong
cause ("must be in the same project"). `_list_recent_docs` was the correct prior
art -- it always excluded by `dataFile.id` -- and both enumerators now share
`_active_data_file_id()` in `commands/assemblypalette/entry.py`. Note the two
consequences: an unsaved document has no `DataFile` at all, so identity-free
matching needs a `try/except` and an empty-id guard; and a filter applied when a
list is *built* does not survive the user switching tabs, so the same check has
to be repeated where the action is taken (`_action_insert_doc`). Object identity
is only usable within a single call chain -- `_palette_was_open_for` compares
with `is` for exactly that reason, and even that comment warns `id()` can
collide once a wrapper is collected. -- `6772f31`,
`docs/arch/Assembly Palette.md`

**Two handlers writing one cache race on every tab switch; write atomically.**
`ptutil.write_json_atomic` (temp file + fsync + `os.replace`) is the rule for
all user-authored state. -- `6772f31`, `c557733`

**Check the Hub version before reloading a document.** Refresh closed and
reopened unconditionally, discarding unsaved edits even when already current.
The comparison lives in an `adsk`-free `logic.py`; a version Fusion will not
report reads as unknown and falls back to reloading. -- `df37588`

**MFGDM GraphQL: anchor on `rootDataComponent.mfgdmModelId` and pass
`component.hub.id` (an `urn:adsk...`), never `app.data.activeHub.id`.** The
shared-part-number rule is `isPresent && isModeled && (len(results) > 1 ||
!isAllReadableByUser || pagination.cursor)`. Model-id access must not run from
`commandCreated`. -- `234b043`, `commands/partnumber_shared/`

**A drawing has no local MFGDM id; reach it through `DataHub.mfgdmId` +
`DataFile.id`.** `item(hubId: hub.mfgdmId, itemId: dataFile.id)` returns a
`DrawingItem` whose `tipDrawing.model.designItem` is the design MFGDM links it
to. It should match the drawing's local `documentReferences`; a Fusion bug
left "Arm1 Drawing Copy" referencing Arm1 locally but linked to Arm1 Copy in
MFGDM, which is why Document Information warns on a disagreement. `DataHub.mfgdmId` is the
`urn:adsk.ace` id GraphQL wants, so no round trip is needed to get it. Two
traps on the way: with a drawing active, `activeProduct.productType` and
`doc.products.item(i).productType` raise `InternalValidationError : adapter`
(branch on `DrawingDocument`), and on the design a drawing referenced,
`design.rootDataComponent` was `None` while the preview
`rootComponent.mfgdmModelId` held the right id -- read the first, fall back
to the second, through `mfgdm_props.design_model_id()`. Reading only the
first made Assign Drawing Number refuse the titleblock sync ("source design
has no MFGDM model id yet") on a design that had one. Probed with the Fusion
MCP on ADSKMVG91G2F5W, pre-production channel, 2026-10-01; not yet seen on
Windows or production. -- `commands/docinfo/`,
`commands/partnumber_shared/mfgdm_props.py`

**An electronics design is four documents linked by cloud references.**
Project `.fprj` (`adsk.electron.EcadDesignDocument`) -> schematic `.fsch`
(`SchematicDocument`) and 2D PCB `.fbrd` (`BoardDocument`); the board -> 3D
PCB `.f3d` (an ordinary `FusionDocument`). A drawing of the 3D PCB
references the *project*, not the 3D PCB it shows. `documentReferences` is
not dependable here: empty on all four when each was opened on its own,
populated on the project and board once a drawing had loaded them, and
raising "non-top-level document" on the hidden copies behind the drawing.
`DataFile.parentReferences` / `childReferences` are the link to use, and a 3D
PCB is recognisable only by having a `.fbrd` parent. MFGDM
answers `item()` for the three electronics files with a `BasicItem` (a file
record, no model); the 3D PCB is a `DesignItem`. Their workspaces are
unpublished and three ids are spelled `...Environement`
(`PCBDesignEnvironement`, `SchEditorEnvironement`, `BoardLayoutEnvironement`);
resolve them by `productType` (`ElectronProjectDocProductType`,
`ElectronSchDocProductType`, `ElectronPcbDocProductType`). The project
workspace has no toolbar tabs: a panel of our own on its `toolbarPanels` is
shown, a control added to its built-in OUTPUTS panel is not. The 3D PCB
workspace hides the UTILITIES tab, so the shared Design panel is unreachable
there. Probed with the Fusion MCP on ADSKMVG91G2F5W, pre-production
2706.0.116, 2026-10-02. -- `commands/_electronics_panels.py`,
`commands/refrences/electronics.py`

**`ui.messageBox` can raise after the user has seen and closed it.** On
pre-production 2706.0.116 (ADSKMVG91G2F5W, 2026-10-02) Document Information's
dialog displayed normally, then raised `RuntimeError: 3 : Cannot send
information to native palette` on close; the `handle_error` box that followed
did the same. It did not reproduce on the next run, nor from a script. When a
message box is the last thing a handler does, catch `RuntimeError` around it
and log, so a close-time fault does not become a second, misleading traceback
box. -- `commands/docinfo/entry.py`

**Fusion IDs use underscores.** Hyphenated IDs log `Component name contains
invalid characters` on every launch (benign but floods crash logs). The
`PT-globparm` parameter-comment sentinel is *data inside users' documents* and
was deliberately kept. Renaming `CMD_ID`s orphans users' QAT/toolbar pins --
say so in the commit. -- `6789216`

**The registry key is the settings key; renames go through
`settings_store.RENAMED_COMMANDS`.** Otherwise every user's enable state for
the command silently resets and a dead key lingers in `preferences.json`.
-- `7dee722`

**`os.access` lies on Windows network shares; probe by writing.** The thumbnail
cache picks `cache/thumbs` vs. the temp dir by attempting a write. -- `14f42ca`

**Compare units on the enums, never on `UnitsManager.defaultLengthUnits`.**
The API reference states that string is reshaped by the user's abbreviation and
symbol preferences -- inches come back as `inch`, `in` or `"` -- and names
`FusionUnitsManager.distanceDisplayUnits` as the consistent answer. There is no
string form for mass at all. The two sides of a units comparison are
`Design.fusionUnitsManager.{distanceDisplayUnits,massDisplayUnits}` and
`app.preferences.defaultUnitsPreferences.itemByName("Design")`; `DistanceUnits`,
`MassUnits` and `UnitSystems` all live in `adsk.fusion`, not `adsk.core`.
Assigning `unitSystem` sets both halves at once, assigning either half flips
`unitSystem` to `Custom`. -- `commands/matchunits/`

**The Manufacture product's units have no API. `UnitSystems.List` and
`UnitSystems.Activate <id>` via `executeTextCommand` are the whole interface.**
`adsk.cam.CAM` does not override `Product.unitsManager`, so it returns the base
`core.UnitsManager` — read-only `defaultLengthUnits`, length only. There is no
`CAMUnitsManager` and no `CAMDefaultUnitsPreferences`. Ids are `MmMKS` and
`InchImperial` for the CAM product; the Design product declares six
(`CmMKS`, `MmMKS`, `MMKS`, `InchImperial`, `Imperial`, `Custom`). Both commands
act on the **active asset**, and `Activate` takes **no target argument** — so
re-check the active workspace immediately before writing, and verify afterwards
that the intended product moved and the other did not. `List` reports the active
system by *name*, and those names are not stable across products (`celsius`
under CAM, `Celsius` under Design), so match the name only within one output.
The setting is per document and survives save/close/reload. Verified on
`ADSKMVG91G2F5W` 2026-09-12. -- `commands/matchunits/mfg.py`

**`unitsManager.evaluateExpression("1")` reads any product's active length unit
as a number.** It interprets `1` in that product's default distance unit and
returns internal units (cm): mm gives 0.1, inch 2.54, cm 1.0, m 100. The stub
documents this outright. It is the way to compare units without touching the
`defaultLengthUnits` string, and it works on the base `UnitsManager`, which is
all the CAM product offers. **It signals failure by returning `-1`, not by
raising** — so a `try/except` guard does not catch it, and an unguarded `-1`
compares as "differs" against every real unit. Reject non-positive values.
-- `commands/matchunits/mfg.py`

**`Design.cast(app.activeProduct)` is `None` in every non-Design workspace.**
`activeProduct` is the *active workspace's* product, so in Manufacture,
Animation, Drawing or Render the cast fails even though the design is right
there. Ask for it by product type instead:
`doc.products.itemByProductType("DesignProductType")`. Getting this wrong is
silent and the symptom is delayed: Match Units repainted its state badge as
"neutral" whenever `documentActivated` fired while Manufacture was active, and
nothing fired on the way back to Design, so the button kept claiming the units
matched. -- `commands/animationnamedview/entry.py`, `commands/matchunits/entry.py`

**A pure module that has to name `adsk` enum values keys its tables by member
name and resolves them against the live classes at start-up.** Hardcoding the
integers mislabels every unit if Autodesk renumbers one, and the test harness
fabricates `adsk` as a `MagicMock` whose attributes answer with mocks rather
than integers, so a hardcoded table could not be tested against the real enums
either. Names this build does not carry are reported, not guessed at.
-- `commands/matchunits/logic.py`

**`addNewExternalComponent(name, folder, transform)` pins the child to
`folder` the moment it runs, so do not create children under a root that has
not been saved yet.** For an unsaved root the only folder
`cache.resolve_target_folder` can offer is the project root; the children went
there while the root itself landed wherever the user chose in Fusion's Save
dialog afterwards (#36, reported from a real project). Requiring the save first
turns that dialog into the folder picker and the children are created beside
the root. -- `commands/assemblybuilder/entry.py`

**A readable `DataFile` is not yet an insertable one.** After a save that
uploads new external documents, `parentDocument.dataFile` first raises, then
returns an object, and `addByInsert(dataFile, transform, True)` on that object
still raises `InternalValidationError : group` until the upload has fully
processed. Seen on ADSKMVG91G2F5W (macOS, 2026-11-03): the DataFile came back
35 s after the flush save, the insert failed, and the identical call succeeded
a minute later through the MCP. Wait for `DataFile.isComplete` (documented
for exactly this: "especially useful when a new file is being saved or
uploaded") before inserting, and retry the insert briefly; a single attempt on
a freshly uploaded file is a coin toss. `DataFile.refresh` is not the tool: it
takes a handler argument and is a synchronous cloud round-trip. -- `commands/assemblybuilder/entry.py`

---

## UI placement

**Unpublished workspace IDs are pinned with a display-name fallback and
logged.** The Animation environment is internally *Publisher*:
`Publisher3DEnvironment`, tab `Animation`, anchor panel `PublisherViewPanel`.
Guessing `FusionAnimationEnvironment` never hit and the name scan logged all
38 workspaces on every load. -- `af05499`

**Placement relative to a native control is probed and self-corrected.** Open
Recent adds its flyout, verifies its index relative to the native Open control,
and recreates it on the other side if a given build interprets `isBefore`
differently; it probes several candidate IDs because Fusion has renamed the
control across releases, and dumps the File dropdown's control IDs under DEBUG.
-- `8a84eab`

**Dead `positionID`s fail silently.** Two anchors pointed at IDs that never
resolved (`PTAT_GetandUpdate` casing; a control in a different panel). Check
that an anchor lives in the same container -- and that it has already been
*placed*: `shareSettings` anchors on `PTSHD_projectInvite`, which starts four
registry entries later, so what Fusion does with that anchor is whatever it
does with an unresolved one (`commands/shareSettings/entry.py`, not yet
verified in Fusion). -- `6789216`

**Placement is discovered where the set of tabs varies.** Measure Path adds
itself to every Inspect panel of every design-product workspace because which
tabs exist depends on version and entitlement. -- `b3bed5f`

**A command's icon and tooltip can be changed at runtime, and Fusion repaints
an already-placed control.** Assigning `CommandDefinition.resourceFolder` (and
`.tooltip`) after the control exists on a panel updates it in place -- no
re-created control, no panel rebuild. That makes a state-reporting button
practical: Match Units ships two full icon sets and points the definition at
`resources/` or `resources/mismatch/` as the active document's units agree with
the application default or not, writing the folder only when the verdict
changes. Verified on `ADSKMVG91G2F5W` 2026-09-11 (channel not pinned -- see
`docs/arch/Match Units.md`). Colour cannot carry such a state: `iconkit`
paints one flat colour per variant and Fusion picks `-dark` / `-disabled` by
filename, so the two sets have to differ geometrically.
-- `commands/matchunits/entry.py`

---

## HTML palettes

**A palette's first paint comes from `init.js`; never make it wait on a message
from the page.** The Document History palette shipped inverted: `init.js`
carried only the theme, the page painted "Reading version history..." and asked
Python for the data over `adsk.fusionSendData`, and the answer never came - the
palette sat on the banner. The DEBUG log named the culprit precisely, by what
was missing: `History Command Created Event` was there, the gather's own log
line was not, and neither was a traceback, so the page had never reached
Python. Preferences and Assembly Palette both send the same handshake and both
looked fine only because each already had its whole state in `init.js`; the
handshake is cache-busting (Fusion's embedded browser caches `init.js` by URL
across palette recreations on Windows), not a data channel. Write the state
before `palettes.add`, answer the handshake from what that read already
produced rather than reading again, and log every action the page sends so the
next silence says which side went quiet. -- `assemblypalette` `htmlReady`,
`dochistory`

**To dock a palette beside the browser, set `dockingState` and stop;
`snapTo()` undocks the browser.** `5c28d4d` docked the Assembly Palette left
and then called `palette.snapTo(browser, PaletteSnapOptionsLeft)`. `snapTo`
returned `True` and pulled the docked `Browser` out into one floating group
with the palette, so the palette opened floating mid-screen. Measured live on
`ADSKMVG91G2F5W` (pre-production, 2706.0.97) with throwaway palettes: setting
`PaletteDockStateLeft` on its own puts a new palette on the outer edge of the
left dock column, directly left of the browser, and `snapTo` undocked the
browser in every order tried. A `True` return from a placement call says
nothing about where the palette ended up; read `left`/`width`/`dockingState`
back. -- `5c28d4d`, `assemblypalette`

**Ship the defaults a new install should start with; `load()` merges stored
values over defaults, so existing users keep their choices.** Six commands ship
disabled via `DEFAULT_DISABLED_COMMANDS`; folder sets are editable and kept
across updates. -- `112d08d`, `dc89a63`

**Nav = General + one entry per group; anything a group owns renders inside
its section.** The per-group split reintroduced duplicate nav entries that a
`CMD_SECTIONS` comment had warned about. Structural fix (`groupExtras()`),
verified headlessly against the real registry: 10 nav entries, 10 sections,
no duplicate labels. Subsections are `<div>`s because the scroll-spy tracks
every `<section>`. -- `522923b`, `00302fd`

**Settings that belong to a command render nested under its row
(`d5bfc76`); commands that are only usable together are one checkbox, enforced
in the settings layer, not painted on in the UI.** The nested-children
presentation from `039bcc2` modelled the wrong thing -- Link / Refresh Global
Parameters mean nothing without Global Parameters and vice versa -- so
`settings_store.COMMAND_SETS` declares the set, `SET_LEAD` maps member to lead,
and both `commands._should_start` and `is_command_enabled` read the lead's
flag. A member's own stored flag is deliberately inert (not migrated), so an
old selectively-disabled state heals itself. The Preferences payload drops
member rows and annotates the lead with what the checkbox covers. Registry
traps in `tests/test_settings_command_sets.py`: every set key is registered and
members share the lead's group. -- `6c554d5`, `5215862`

**Unrelated controls get their own titled blocks, and copy says what a button
does.** Beta mode vs. the settings file; "Import" replaces every preference and
applies after restart. -- `6f06624`

**No native `title` tooltips; theme scrollbars with `-webkit-` pseudo-elements
only.** `scrollbar-width`/`scrollbar-color` make Chromium drop the
pseudo-elements. -- `d5bfc76`, `f104dcc`

**A palette-driven run that pumps events must lock its trigger on both
sides.** Assembly Builder's Create Assembly saves, waits on uploads and shows a
progress dialog, all from `incomingFromHTML`, and every pumped wait delivers
page events, so the still-visible palette could start a second run on the same
document. The page sets a `buildRunning` flag on send (button disabled and
relabelled), Python holds `_build_in_progress` for the duration and drops
repeat messages, and a `finally` replies `setBuildState "idle"` so the page
recovers after an early return. While there: a `ProgressDialog` is hidden in a
`finally`, a pass that reads a just-flushed child's `DataFile` waits for the
upload the same way the next pass already did, and `addByInsert`'s `None`
return is not counted as a success. -- `commands/assemblybuilder/entry.py`

---

## Python and portability

**`lib/ptAddInUtils/__init__.py` import order is load-bearing.** isort moved
`attributes_utils` ahead of `general_utils` and raised `cannot import name
'app' (partially initialized module)`. Pinned with `# ruff: noqa: I001` and a
per-file ignore. -- `0b179cd`

**`config.py` imports ptutil before it defines `DEBUG` and `CACHE_PATH`.**
Import-time `getattr(config, ...)` in `general_utils` latched `DEBUG=False`
for the life of the session -- no log output ever, even with `.debug` present,
probably since the merge. `log()` now re-resolves flags lazily. Regression test
covers the partial-import capture. -- `018f0c7`

**`os.path.normcase` folds case only on Windows.** A Windows-casing assertion
failed on the Linux CI runner. Fusion only runs on case-insensitive
filesystems, so `.casefold()` explicitly everywhere. -- `4cb4901`

**Platform-specific path resolvers need tests that run the other platform's
branch.** Change Cycle Color's `fusion_install.py` had macOS-only shapes for the
Fusion interpreter and lighting-environment paths that survived because nothing
exercised the Windows branches; the helpers now take the platform as an
argument so both run from any host. -- `25d5f48`, `93c6b36`

**OR permission bits, never assign them.** `stat.S_IWRITE` assigned over the
mode left POSIX entries at `0o200`, so a directory lost its traverse bit and
`rmtree` could no longer descend. -- `19ac0f7`

**`exit()` inside a Fusion handler raises `SystemExit`, which `except
Exception:` does not catch.** `shareDocument/entry.py` still ends its
empty-link path with `exit(0)`, leaving the progress bar shown and the
`SystemExit` to propagate through `add_handler`'s wrapper. Return from the
handler instead. -- found in the 2026-09-30 documentation review, not yet
fixed

**Bare `except:` is banned; intentional no-op property touches are written
`_ = obj.prop` so B018 does not flag them and readers see the intent.**
`doc.documentReferences.count` is touched on purpose to force a raise for
non-top-level documents. -- `1feb976`, `79ca8e3`

**Stdlib only, everywhere.** Fusion's embedded Python has no Pillow, no pip;
the add-in has no runtime dependencies and the dev tools shell out (`git`,
`pandoc`, `xelatex`) rather than import. Icons are rendered with
`zlib`/`struct`. -- `e263d4e`, `a99202d`

**API enum members are build-dependent; never read one at import time
without a guard.** `adsk.fusion.JointTypes.InferredJointType` is in the
reference (value 7, "introduced July 2015") and present on macOS, yet the
Windows pre-production bindings of 2706.0.97 raised `AttributeError` on it,
and because Export SysML built its joint-type table at module level the whole
command failed to load on that channel while every other command started. The
line had been there since `3c89be7c`; the channel exposed it, not an edit.
Look enum members up by name (`getattr(enum, "Member", None)`) and skip the
ones the running build lacks, so the command loads everywhere and degrades to
a default label instead of not existing. Test the table against a stub enum
missing a member. Same family as rule 11: probe candidates, do not assume the
reference and the binding agree. -- #15

---

## Tooling, CI, docs, release

**Run `ruff format .` before every commit; the check is a hard gate.** Two
feature commits landed unformatted and every CI run failed at the formatting
step until a follow-up reformat. Mechanical reformats are isolated commits and
are listed in `.git-blame-ignore-revs` so they do not mask authorship.
-- `ef424c6`, `0de55c8`, `972c448`, `5603e14`

**The ruff pin in `ci.yml` equals the version that formatted the tree.** CI ran
0.15.12 while the dev venv ran 0.15.20; the version that formats was not the
version that gates. -- `ef14b11`

**Ignore generated palette files by glob, not one path per palette.** A
palette added on a branch had no ignore rule on other branches and left a
folder holding only its generated `init.js`. -- `20efeea`

**`settings/preferences.json` is git-ignored and machine-local.** Its status
flip-flopped (tracked in `c031be8`, untracked in `270047d`); the final state is
ignored, generated from registry defaults on first run, and *forbidden* in the
release build. -- `270047d`, `1cb6d3e`

**The release zip is `git ls-files` minus explicit exclusions, and the
exclusion list is pinned by tests.** Anything newly tracked ships unless
excluded in `tools/release/build_release.py`; update
`tests/test_release_build.py` in the same commit. `.debug`, `.env` and
`settings/preferences.json` abort the build if ever tracked. -- `1cb6d3e`

**`README.pdf` is regenerated in the same commit as `README.md`, and the gate
is now mechanical.** The build audits overfull boxes and undefined references
and fails on either; `---` in the README is a print page break; pipe-table
widths come from a Lua filter that pools tables sharing a header. After the PDF
went stale once more (`b5946ea` -> `f93ec75`), every build stamps
`readme-sha256:<hash of README.md>` into the PDF's Subject metadata;
`build_readme_pdf.py --check` compares it with no pandoc needed and runs as a
CI gate and as a pytest case (`tests/test_readme_pdf_build.py`), and
`build_release.py` runs `--if-stale` before zipping and aborts if it cannot
rebuild. -- `48722db`, `a99202d`, `28188f7`

**Icons are generated and pinned.** Five commands shipped byte-identical
copies of another command's icon. `tests/test_command_icons.py` checks
presence, 8-bit RGBA, size-matches-filename and no duplicate art. Redraw the
16 px variant instead of scaling. -- `e263d4e`

**The per-command contract is enforced from the registry, not one command at a
time.** Rules 9 (`_`-only IDs), 15 (registry entry, `CMD_Description`, docs
pair, arch index, README row) and 20 (no `doExecute` in `commandCreated`) were
each asserted for a single command -- `tests/test_exportsysml_entry.py` -- or
filtered on the function name `command_created`, which left the five
differently named `commandCreated` handlers (assemblypalette, favorites,
openrecent) unguarded. `tests/test_command_contract.py` now iterates
`command_registry.iter_commands()` and `tests/test_command_abort.py` derives
the guarded set from `add_handler(<x>.commandCreated, ...)` registrations.
Every pre-existing gap is a `KNOWN_*` allowlist asserted equal to the tree
(two missing arch notes, five missing arch-index rows, three f-string
`CMD_ID`s containing a space, four `time.sleep` sites), so the lists shrink
as gaps are fixed and cannot be grown quietly. -- `6789216`, `aa6802e`,
`14871d7`, `f0ff1af`

**The `.debug` marker drives `DEBUG`, the debugpy server and all logging; it
is git-ignored so a distribution is always in ship mode.** When DEBUG is on,
`ptutil.log` also appends to `cache/powertools-debug.log` (5 MB cap) -- before
that there was literally no add-in log file to collect. -- `fe5efcb`, `f388ad9`,
`16be595`

**Every diagnostic goes through `ptutil.log`; a local helper may only wrap
it.** `commands/assemblypalette` once carried a `_diag` helper that wrote to
Fusion's **Text Commands** window directly, so nothing it logged reached
`cache/powertools-debug.log`. During the gallery auto-refresh attempt every
refresh decision went through it, and when the crash happened none of that
reasoning survived in the file that gets collected -- the investigation had
to proceed from the CER stack alone. `_diag` now delegates to `ptutil.log`
with a prefix (`fdb334f`); a trace that must outlive the session goes through
`ptutil.log`, nothing else.

**Debugging setup traps (macOS/Zed)** are in [debugging.md](debugging.md):
Fusion's Python has no pip; `in_process_debug_adapter=True` or a second Fusion
launches; Zed wants `connect`, not `tcp_connection`; the VS Code Debug button
pre-empts `listen()`; Zed downloads its own debugpy unless `dap.Debugpy.binary`
is set. -- `2315139`, `16be595`

---

## Security hardening already in place

Do not regress these (`a06e049`, `266e2c2`):

- Clipboard/URL/log-viewer sinks are de-shelled (`subprocess` argument lists,
  no `shell=True`); PowerShell path interpolation is escaped; URLs are
  scheme-guarded to http(s).
- Export filenames are sanitised; BOM CSV cells are neutralised against
  formula injection (`tests/test_csv_injection.py`).
- Document names are HTML-escaped in share dialogs.
- `settings_store.validate()` rejects unknown top-level keys on import.
- Team Add-ins extracts with a zip-slip guard, refuses to overwrite PowerTools
  itself (`installer.is_self`), never uninstalls, and verifies re-uploads by
  sha256 so identical content never restarts a working add-in.

---

## Process lessons

- **Verify API property names against the official reference, not memory**
  (`a1d22e1`, `0a228c8`, `20c0976` all say so explicitly).
- **A green validator is necessary, not sufficient — open the file in the tool
  it is for.** The SysML export bound its connector ends by name
  (`connect occurrenceOne references a to occurrenceTwo references b`). That is
  exactly the OMG grammar, a headless SysML v2 validator passed it, and five
  hand-built variants of the same model all parsed and linked cleanly — yet a
  SysML viewer stopped showing the joints as relationships at all. The
  validator checks parse and link; it does not derive the interconnection view
  a reader draws. **Prefer the canonical shorthand** (`connect a to b`) over a
  more explicit form that says the same thing: the named ends carried no
  information the argument order did not already carry, so the verbosity bought
  nothing and cost compatibility. See `docs/arch/Export SysML.md`.
- **Reading a grammar is not running a parser, in both directions.** The same
  export's `end [1] part x : T;` looked *illegal* on a strict reading of the
  OMG BNF (`OccurrenceUsagePrefix` starts from `BasicUsagePrefix`, which has no
  `end`), and the parser accepted it. Working code was nearly "fixed" on the
  strength of a grammar reading. Probe first.
- **Two exports of the same document, before and after, are the cheapest real
  regression test available.** A pair taken from one espresso machine caught
  two defects no synthetic fixture had: a duplicate `part def 'Connector'` that
  made the whole file invalid, and joint origins emitted as `5.68989e-15`
  because a rule written for mass ("never flatten a tiny value to zero") is
  wrong for a coordinate.
- **Say what was not verified.** "Not yet exercised in Fusion" appears in the
  commits where it was true; pure-logic tests prove logic, not Fusion
  behaviour.
- **Read the log before theorising.** Several fixes cite the exact DEBUG log
  line or CER stack that pinned the cause; two "Preferences needs a document"
  reports had different root causes.
- **Descriptions and doc text come from `docs/`, not invented** (`aa6802e`).
- **A commit message explains why**, cites prior hashes it corrects or builds
  on, and closes the issue (`Closes #N`).
- **No pull requests.** Branch, commit, merge to `main`, push, delete the
  branch locally and on `origin`. This had to be corrected more than once, so
  it is the standing default, not a per-task question. Long form:
  [`.agent/workflow.md`](../../.agent/workflow.md).
- **Scope a ban to the callback that earned it.** The `doExecute` fix
  (`14871d7`, `a90be46`, `5bae0e3`) removed 13 calls from `command_created`,
  and the immediate follow-up question was whether the legitimate uses had
  been broken too. They had not — three sites outside `createCommand` are
  deliberate — but the rule as first written did not say so, which is how a
  correct fix becomes a future regression. When writing down a prohibition,
  record the surviving exceptions and why they are safe.
- **State the mechanism, not just the outcome.** "Removed the doExecute calls"
  was not a usable answer; "the ban is `command_created` only, because it runs
  inside `createCommand`; here are the three remaining sites" was.
- **A tool invocation that fails on the dev machine costs every session.**
  `AGENTS.md` told agents to run `python -m pytest -q`, which has never worked
  here (pytest is only in `.venv`). Verify the commands you document by
  running them.
- **Architecture docs describe the as-is state; the journey goes in a
  Learnings section or in this ledger.** The dev and arch docs had
  accumulated "was moved from", "previously", "no longer" narrative and
  commit hashes inside design sections, a file-structure reference showing a
  folder that had been renamed, a shared flyout the bootstrap had stopped
  creating, and a "System context" diagram copied into every command note.
  The owner's correction (2026-09-30): document what the code is today; when
  an event is a learning, put it in a separate, clearly headed section;
  reference and explain the shared modules; keep only diagrams that earn
  their place; name the tests. The rule lives in
  `.claude/rules/docs-release.md`, the template in `docs/arch/index.md`. A
  doc claim that has not been checked against the source is not verified --
  the review found notes naming handlers, helpers, anchors and placements
  that did not match the code.
- **A resume must not re-open the document the previous attempt died on.**
  Bottom-Up Update crashed twice on 2026-10-20 (`ADSKMVG91G2F5W`,
  pre-production): identical CER stacks, a segfault in `Entity::unsubscribe`
  under `XRefUtil::XRefUpdater`'s destructor inside
  `FusionDocument.updateAllReferences()`, on the same document both times,
  with Fusion's app log reporting leaked `FusionComponent`/`ACTComponent`
  entities for the two freshly saved children and thirty
  `NEUTRON_BUG_ALERT(Corrupted Passive Ref with invalid segment)` lines. The
  sibling assembly with the same shape had passed the same step thirty
  seconds earlier, and a manual Refresh in the QAT on the crashing document
  succeeded: document-specific, Fusion-side, and uncatchable from Python. The
  second crash was self-inflicted -- resume keyed only on the last
  `SAVE_UPLOAD_COMPLETE`, so it opened the same document again. The run now
  writes `CHECKPOINT|OPEN_BEGIN` before every open; an open with no later
  checkpoint in its attempt marks a crash suspect that the next attempt
  skips unless asked to retry (`_extract_crash_suspects`). The general
  shape: when a step can fault natively, record *intent* before it, not
  just success after it, or the recovery path repeats the fault. CER
  folders `1792507440453` and `1792511551459`.

---

*Copyright © 2026 IMA LLC. All rights reserved.*
- **A fix list is a closed scope; new findings go on the list, not into the
  work.** The 2026-09-30 hazard review fixed six items and each one surfaced
  more: the rule-6 guard found three unlisted close-in-execute sites, the
  early-return guard flagged a fourth command, the probe exposed a
  `documentOpened` side effect -- and every one was pulled into the work
  instead of onto the list. The owner's correction: bug finding and fixing
  falls into a trend where "every finish adds another fix, then that fix ends
  only to add more." A guard or test that reveals extra sites pins them in an
  allowlist with a note; a review file records them; the owner decides whether
  they become work. Say "found X, not fixing, on the list", and end each item
  at its commit.
