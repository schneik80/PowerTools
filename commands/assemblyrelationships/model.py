# Copyright (C) Industrial Machine Arts LLC WA, USA - All Rights Reserved
#
# This source code is protected under international copyright law.  All rights
# reserved and protected by the copyright holders.
#
# This file is confidential and only available to authorized individuals with the
# permission of the copyright holders.  If you encounter this file and do not have
# permission, please contact the copyright holders and delete this file.

"""Pure logic for Assembly Relationships: no ``adsk``, no package imports.

Everything that decides *what the palette says* lives here so it can be tested
without Fusion: which collection a timeline entity belongs to, whether a scan
is long enough to show progress, and what a Capture Position changed between
two recorded assembly states. A wrong answer in the last one would look exactly
like a right one, which is why it is not in ``entry.py``.
"""

from __future__ import annotations

import math

# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------

CONSTRAINTS = "constraints"
JOINTS = "joints"
AS_BUILT = "asBuiltJoints"
CAPTURES = "captures"
MOTION = "motion"
CONTACTS = "contacts"

# (key, label) in the order the tree shows them.
COLLECTIONS = (
    (CONSTRAINTS, "Constraints"),
    (JOINTS, "Joints"),
    (AS_BUILT, "As-Built Joints"),
    (CAPTURES, "Capture Positions"),
    (MOTION, "Motion Relationships"),
    (CONTACTS, "Contact Sets"),
)


def build_tree(items: list[dict]) -> list[dict]:
    """Group *items* into the palette's collections, dropping the empty ones.

    Items keep the order they were scanned in, oldest first within a component.
    """
    groups = {key: [] for key, _ in COLLECTIONS}
    for item in items:
        groups[item["kind"]].append(item)
    return [
        {"key": key, "label": label, "items": groups[key]}
        for key, label in COLLECTIONS
        if groups[key]
    ]


# ---------------------------------------------------------------------------
# Degrees of freedom
# ---------------------------------------------------------------------------

# Joint type label -> its driven values: (attribute stem, label, "length"|"angle").
# ``<stem>Value`` is the value and ``<stem>Limits`` its limits on every
# JointMotion subclass, which is what lets one table drive them all.
JOINT_DOFS = {
    "Rigid": (),
    "Revolute": (("rotation", "Rotation", "angle"),),
    "Slider": (("slide", "Slide", "length"),),
    "Cylindrical": (
        ("rotation", "Rotation", "angle"),
        ("slide", "Slide", "length"),
    ),
    "Pin-Slot": (
        ("rotation", "Rotation", "angle"),
        ("slide", "Slide", "length"),
    ),
    "Planar": (
        ("rotation", "Rotation", "angle"),
        ("primarySlide", "Primary slide", "length"),
        ("secondarySlide", "Secondary slide", "length"),
    ),
    "Ball": (
        ("pitch", "Pitch", "angle"),
        ("yaw", "Yaw", "angle"),
        ("roll", "Roll", "angle"),
    ),
}


def dof_summary(joint_type: str, locked: bool = False) -> str:
    """Describe the freedom a joint leaves, e.g. ``1 (Rotation)``."""
    dofs = JOINT_DOFS.get(joint_type)
    if dofs is None:
        return "Unknown"
    if not dofs:
        return "0"
    names = ", ".join(label for _, label, _ in dofs)
    if locked:
        return f"0 (locked: {names})"
    return f"{len(dofs)} ({names})"


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------

# Cost of a scan, fitted to runs in Fusion 2707.1.38 on G16Win: 80 ms for 241
# relationships, 285 ms for 484. It has a squared term because Fusion takes
# longer over each property the longer the design is.
SECONDS_PER_RELATIONSHIP = 1e-4
SECONDS_PER_RELATIONSHIP_SQUARED = 1e-6

# A bar that flashes past is worse than none, so progress is shown only when
# the whole scan is expected to take longer than this.
PROGRESS_THRESHOLD_SECONDS = 1.0


def estimate_seconds(total: int, done: int = 0, elapsed: float = 0.0) -> float:
    """Predict the duration of a scan of *total* relationships.

    Before anything is scanned the measured cost is used. After that
    the scan's own rate is, because it already reflects this machine and this
    assembly.
    """
    if total <= 0:
        return 0.0
    if done > 0:
        return elapsed * total / done
    return (
        total * SECONDS_PER_RELATIONSHIP + total**2 * SECONDS_PER_RELATIONSHIP_SQUARED
    )


def should_show_progress(total: int, done: int = 0, elapsed: float = 0.0) -> bool:
    """True when a scan is expected to be long enough to be worth a bar."""
    return estimate_seconds(total, done, elapsed) >= PROGRESS_THRESHOLD_SECONDS


# ---------------------------------------------------------------------------
# Capture Position analysis
# ---------------------------------------------------------------------------

# Below these a difference is solver noise, not a move. Fusion's internal
# units: centimetres and radians.
LENGTH_TOLERANCE = 1e-5
ANGLE_TOLERANCE = 1e-5

# How a component is held: Fusion has two separate mechanisms, and only a pin is
# a timeline object.
PINNED = "pinned"
TO_PARENT = "parent"
FREE = ""
GROUNDING = {
    PINNED: "Grounded (pinned)",
    TO_PARENT: "Grounded to parent",
    FREE: "Not grounded",
}

IDENTITY = (1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0)


def relative_matrix(parent, child) -> tuple:
    """``inverse(parent) * child`` for two rigid row-major 4x4 matrices."""
    out = [0.0] * 16
    delta = [child[4 * r + 3] - parent[4 * r + 3] for r in range(3)]
    for row in range(3):
        axis = (parent[row], parent[4 + row], parent[8 + row])
        for col in range(3):
            out[4 * row + col] = sum(axis[k] * child[4 * k + col] for k in range(3))
        out[4 * row + 3] = sum(axis[k] * delta[k] for k in range(3))
    out[15] = 1.0
    return tuple(out)


def movement(before, after) -> tuple[float, float]:
    """``(distance, angle)`` between two rigid row-major 4x4 matrices.

    The angle comes from ``atan2`` of the rotation's sine and cosine parts:
    ``acos`` of the trace alone loses half its digits near zero and would report
    a small turn as none, or noise as a turn.
    """
    distance = math.dist(
        (before[3], before[7], before[11]), (after[3], after[7], after[11])
    )
    turn = relative_matrix(before, after)
    sine = math.hypot(turn[9] - turn[6], turn[2] - turn[8], turn[4] - turn[1])
    cosine = turn[0] + turn[5] + turn[10] - 1.0
    return distance, math.atan2(sine, cosine)


def _moved_components(before: dict, after: dict) -> list[dict]:
    """Components whose position changed, not counting ones merely carried along.

    A child whose place *within its parent* is unchanged has not been moved by
    the capture; listing it beside the parent would bury the real change.
    """
    moved = []
    for path, now in after.items():
        was = before.get(path)
        if was is None:
            continue
        old, new = was["matrix"], now["matrix"]
        parent = now.get("parent")
        if parent in after and parent in before:
            old = relative_matrix(before[parent]["matrix"], old)
            new = relative_matrix(after[parent]["matrix"], new)
        distance, angle = movement(old, new)
        if distance > LENGTH_TOLERANCE or angle > ANGLE_TOLERANCE:
            moved.append(
                {
                    "path": path,
                    "name": now["name"],
                    "distance": distance if distance > LENGTH_TOLERANCE else 0.0,
                    "angle": angle if angle > ANGLE_TOLERANCE else 0.0,
                }
            )
    return moved


def _joint_changes(before: dict, after: dict) -> list[dict]:
    """Joints whose lock or driven values differ between the two states."""
    changes = []
    for key, now in after.items():
        was = before.get(key)
        if was is None:
            continue
        values = []
        for stem, label, unit in JOINT_DOFS.get(now["type"], ()):
            old, new = was["values"].get(stem), now["values"].get(stem)
            if old is None or new is None:
                continue
            tolerance = ANGLE_TOLERANCE if unit == "angle" else LENGTH_TOLERANCE
            if abs(new - old) > tolerance:
                values.append(
                    {"label": label, "unit": unit, "before": old, "after": new}
                )
        lock = None
        if bool(was["locked"]) != bool(now["locked"]):
            lock = "locked" if now["locked"] else "unlocked"
        if values or lock:
            changes.append(
                {
                    "name": now["name"],
                    "type": now["type"],
                    "lock": lock,
                    "values": values,
                    "components": now["components"],
                }
            )
    return changes


def compare_states(before: dict, after: dict, grounded_since: list[str]) -> dict:
    """What a Capture Position changed.

    Args:
        before: State with the timeline marker just before the capture:
            ``{"components": {path: {...}}, "joints": {key: {...}}}``.
        after: The same with the marker just after it.
        grounded_since: Paths with a Pin or Unpin in the timeline since the
            previous capture. Fusion records grounding as its own timeline
            object ahead of the capture, so *before* already includes it and
            comparing the two states alone would never report it.

    Returns:
        ``grounding`` (changed), ``groundedNow`` (all), ``moved``, ``joints``
        (changed) and ``lockedNow`` (all).
    """
    parts_before, parts_after = before["components"], after["components"]
    changed = set(grounded_since)
    for path, now in parts_after.items():
        was = parts_before.get(path)
        if was is not None and was["grounding"] != now["grounding"]:
            changed.add(path)

    def brief(path, part):
        return {"path": path, "name": part["name"], "grounding": part["grounding"]}

    return {
        "grounding": [brief(p, c) for p, c in parts_after.items() if p in changed],
        "groundedNow": [brief(p, c) for p, c in parts_after.items() if c["grounding"]],
        "moved": _moved_components(parts_before, parts_after),
        "joints": _joint_changes(before["joints"], after["joints"]),
        "lockedNow": [
            {"name": j["name"], "type": j["type"], "components": j["components"]}
            for j in after["joints"].values()
            if j["locked"]
        ],
    }


def affected_paths(diff: dict) -> list[str]:
    """Paths a capture touched, each once, in the order they are reported."""
    seen: dict[str, None] = {}
    for part in (*diff["moved"], *diff["grounding"]):
        seen.setdefault(part["path"])
    for joint in diff["joints"]:
        for component in joint["components"]:
            if component.get("path"):
                seen.setdefault(component["path"])
    return list(seen)


def capture_sections(diff: dict, fmt) -> list[dict]:
    """Turn a :func:`compare_states` result into property-table sections.

    Args:
        diff: The result to describe.
        fmt: ``fmt(value, "length"|"angle") -> str`` in the document's units.
    """

    def row(label, value):
        return {"label": label, "type": "text", "value": value, "editable": False}

    sections = []
    grounding = [row(c["name"], GROUNDING[c["grounding"]]) for c in diff["grounding"]]
    sections.append({"title": "Grounding changed", "rows": grounding})

    moves = []
    for part in diff["moved"]:
        text = [fmt(part["distance"], "length")] if part["distance"] else []
        if part["angle"]:
            text.append(f"turned {fmt(part['angle'], 'angle')}")
        moves.append(row(part["name"], ", ".join(text)))
    sections.append({"title": "Components moved", "rows": moves})

    joints = []
    for joint in diff["joints"]:
        if joint["lock"]:
            freedom = dof_summary(joint["type"], joint["lock"] == "locked")
            verb = joint["lock"].capitalize()
            joints.append(row(joint["name"], f"{verb}, degrees of freedom {freedom}"))
        for value in joint["values"]:
            was, now = (fmt(value[k], value["unit"]) for k in ("before", "after"))
            joints.append(
                row(f"{joint['name']} {value['label'].lower()}", f"{was} → {now}")
            )
    sections.append({"title": "Joints changed", "rows": joints})

    held = [row(c["name"], GROUNDING[c["grounding"]]) for c in diff["groundedNow"]]
    held += [row(j["name"], "Locked joint") for j in diff["lockedNow"]]
    sections.append({"title": "Held at this capture", "rows": held})
    for section in sections:
        if not section["rows"]:
            section["empty"] = "None"
    return sections
