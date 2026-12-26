# Assembly Relationships

[Back to README](../README.md)

## Overview

Assembly Relationships lists every constraint, joint, capture position, motion relationship and contact set defined in the active document, highlights what each one affects, and shows its properties for editing.

In Fusion these are spread across the browser and the timeline, and a capture position does not say what it captured. This palette puts them in one tree, and for a capture position compares the assembly before and after it.

## Prerequisites

- A design with design history (a timeline). It does not have to be saved.

## Where to find it

**Utilities** tab › **Power Tools** panel › **Assembly Relationships**, in the Design workspace.

## How to use

1. Select **Assembly Relationships**. The palette opens with the tree above and an empty properties area below.
2. Select a relationship. It is highlighted in the graphics, the browser and the timeline, together with the components it affects, and its properties are shown below.
3. Select the arrow beside a relationship to see its components. Select one to highlight only that component.
4. Change a property. Press **Enter** or leave the field to apply it, or **Esc** to put the old value back. Dimensions accept expressions, such as `width / 2`.

Select a heading in the properties area to collapse or expand that section; it stays that way for the next relationship you select. Drag the line between the two areas to resize them. The tree works like the browser: each kind of relationship and each joint type has its own icon, and the first two buttons at the top right expand or collapse everything. The arrow keys move through the tree and **Enter** selects. The palette follows the active document and updates as you work; the last button at the top right reads the document again.

A progress bar appears only when the document is large enough for the list to take about a second or more.

## What it lists

Collections with nothing in them are not shown.

| Collection | Contents | Editable properties |
|---|---|---|
| Constraints | Constraint sets and tangent relationships | Name, suppressed, visible; for each constraint in a set: suppressed, offset or angle, flipped, limits |
| Joints | Joints | Name, locked, suppressed, visible, offsets and angles, position, limits, rest position |
| As-Built Joints | As-built joints | Name, suppressed, visible, position, limits, rest position |
| Capture Positions | Position captures | Name |
| Motion Relationships | Motion links | Name, reversed, suppressed, the two linked values |
| Contact Sets | Contact sets | Name, suppressed |

Only relationships defined in the active document are listed, including those in its local subassemblies. Relationships inside a referenced component belong to that component's document; open it to see them.

## Capture positions

Select a capture position to see what changed at that point in the timeline:

| Section | Meaning |
|---|---|
| Grounding changed | Components pinned or released since the capture before it |
| Components moved | How far each component moved and turned. A component carried along by its parent is not listed |
| Joints changed | Joint positions before and after, and joints that were locked or unlocked, with the degrees of freedom left |
| Held at this capture | Everything that was grounded, grounded to its parent, or locked at that moment |

The comparison rolls the timeline to the capture and back. In a document with more than 500 timeline features it runs when you select **Analyze**.

## Limitations

- **Flipped** is shown for joints but cannot be changed here: setting it from an add-in can crash Fusion. Use **Edit Joint**. Constraints can be flipped.
- A capture cannot be analyzed, nor a constraint flipped, while components have been moved and not captured, because rolling the timeline would discard those moves. Use **Capture Position** or **Revert** first.
- Selecting a constraint set highlights its components but not its timeline feature. Fusion does not let an add-in select a constraint set.
- Relationships after the timeline marker are listed as rolled back and are read only.
- Rigid groups are not listed.

> **Developers:** see the [architecture notes](./arch/Assembly%20Relationships.md).

---

[Back to README](../README.md)

*Copyright © 2026 IMA LLC. All rights reserved.*
