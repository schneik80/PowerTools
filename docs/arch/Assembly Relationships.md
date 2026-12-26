# Assembly Relationships — Architecture

[← Assembly Relationships guide](../Assembly%20Relationships.md)

| | |
|---|---|
| **Command ID** | `PTAT_assemblyrelationships` |
| **Registry** | group `assembly` (`Assembly`); enabled by default |
| **UI location** | Power Tools panel via [`_ui_bootstrap.get_power_tools_panel`](architecture.md#_ui_bootstrap); not promoted. Palette `config.assembly_relationships_palette_id` |
| **Files** | `commands/assemblyrelationships/entry.py` (lifecycle, palette, work queue), `relations.py` (reading, rolling and editing through the API), `model.py` (pure logic), `resources/html/`, `resources/generate_icons.py` |
| **Shared helpers** | `ptutil.add_handler`, `log`, `handle_error`, `perf_timer`, `is_user_document` |
| **Tests** | `tests/test_assemblyrelationships_model.py` |

## Purpose

One tree of the relationships the active document defines, with cross
highlighting and an editable property table, and a before/after comparison for
each Capture Position.

## How it is wired

- `command_created` queues `open`. Everything the page or Fusion asks for goes
  through one queue: `threading.Timer` -> `fireCustomEvent`
  (`PTAT_assemblyrelationships_work`) -> `_work()`, so nothing runs inside a
  palette, document or command event.
- `documentActivated`, `documentClosed` and `commandTerminated` only queue work;
  they read nothing from the model.
- `Scanner` reads in slices of 0.1 s, one per main-loop turn. A `select`,
  `describe`, `analyze` or `edit` that arrives during a scan waits for it.
- After any command the document is scanned again if a scan costs under 0.1 s;
  otherwise only if the timeline's length or marker changed.
- `PropertyTable` declares each row once with its getter and setter. The page
  gets a property id made of section number and label, and sends it back with an
  edit; the table is rebuilt before the edit is applied.

| Page -> Python | Python -> page |
|---|---|
| `htmlReady`, `refresh` | `setState` (also `init.js`), `setProgress`, `scanned` |
| `select {key, component?}`, `describe {key}` | `setProperties` |
| `analyze {key}`, `edit {key, prop, value}` | `setProperties`, `setError` |

## Capture analysis

`relations.analyze_capture` rolls the marker to just before and just after the
snapshot and reads every occurrence's transform and grounding and every joint's
values and lock. `model.compare_states` works out what changed; a child is
compared relative to its parent, so being carried along is not a move. Pinning
is a timeline step of its own ahead of the capture, so it is found by comparing
with the state after the previous capture.

`rolled_to` guards every roll: it refuses while moves are uncaptured, opens a
collapsed group, and restores the marker and the group.

## Timings

Fusion 2707.1.38 production, G16Win (Windows 11), as-built joints between empty
components:

| Relationships | Timeline objects | Scan | Capture analysis |
|---|---|---|---|
| 11 | 51 | 3 ms | 3–40 ms, including the selection |
| 241 | 484 | 80 ms | — |
| 394 | 790 | — | 382 ms |
| 484 | 968 | 285 ms | — |

`model.estimate_seconds` is fitted to these: the bar is shown when a scan should
take a second or more, about 950 relationships. That size is extrapolated, not
measured. Once a scan is running its own rate replaces the estimate. The bar
itself was exercised in Fusion by lowering the threshold.

## Learnings

- **`Timeline.item(i)` rebuilds the whole list on every call** (0.75 ms at 789
  objects, whatever the index), and `TimelineObject.index` costs nearly as much.
  Walking the timeline is quadratic. The components' collections hold the same
  relationships; both ways were compared in Fusion and matched.
- **Setting `Joint.isFlipped` corrupts Fusion's heap.** It needs the marker
  before the joint; `rollTo(True)` / `isFlipped = …` / `moveToEnd()` with no
  other code crashed Fusion (`0xc0000374`) on round 2; through the palette it took 9
  to 20. The crash surfaces later, in whatever allocates next. The same sequence on a constraint
  definition ran 173 rounds without a fault.
- **Rolling the marker silently discards uncaptured moves**
  (`design.snapshots.hasPendingSnapshot`).
- **A member of a collapsed timeline group** has no `index` and cannot be rolled
  to until the group is opened.
- **Rolled-back objects are still in the collections**; ask
  `timelineObject.isRolledBack`.
- **A relationship in a nested component cannot be selected** until it is taken
  into the root's context with `createForAssemblyContext`.
- **`AssemblyConstraintSet` is not selectable.** The undocumented
  `Selections.Add` text command selects it, does not light up the timeline, and
  was followed by a crash. Do not use it.

## Referenced components

Skipped through `Occurrence.isReferencedComponent`. The owner confirmed on a
real assembly with referenced components (55 relationships, scanned in 12 ms;
G16Win, production, 2026-12-26) that relationships inside them are not listed.

## Not yet exercised

- macOS, and the pre-production channel.
- Whether analyzing a capture marks a clean, saved document as modified.

---

[← Assembly Relationships guide](../Assembly%20Relationships.md) | [Architecture index](index.md)

*Copyright © 2026 IMA LLC. All rights reserved.*
