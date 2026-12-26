# Copyright (C) Industrial Machine Arts LLC WA, USA - All Rights Reserved
#
# This source code is protected under international copyright law.  All rights
# reserved and protected by the copyright holders.
#
# This file is confidential and only available to authorized individuals with the
# permission of the copyright holders.  If you encounter this file and do not have
# permission, please contact the copyright holders and delete this file.

"""Reading and editing relationships through the Fusion API.

Everything here runs on Fusion's main thread. Three facts, each found by probing
Fusion 2707.1.38, shape this module:

* **What this document defines is what its own components hold.** That is the
  same set its timeline lists, and far quicker to read (see :class:`Scanner`).
  Relationships inside a referenced component belong to that document. Contact
  sets are stored on the design and absent from every timeline.
* **Rolling the marker discards uncaptured moves**, silently. Anything that
  rolls goes through :func:`rolled_to`, which refuses while there are any.
* **An object in a collapsed group has no index** and cannot be rolled to.
  ``rolled_to`` opens the group first and closes it again.
"""

from __future__ import annotations

import time
from contextlib import contextmanager

import adsk.core
import adsk.fusion

from ...lib import ptAddInUtils as ptutil
from . import model

# Looked up by name: enum members are build-dependent (#15).
_JOINT_TYPE_LABELS = (
    ("RigidJointType", "Rigid"),
    ("RevoluteJointType", "Revolute"),
    ("SliderJointType", "Slider"),
    ("CylindricalJointType", "Cylindrical"),
    ("PinSlotJointType", "Pin-Slot"),
    ("PlanarJointType", "Planar"),
    ("BallJointType", "Ball"),
)
_MOTION_LABELS = (
    ("RevoluteJointRotateMotionType", "Rotation"),
    ("SliderJointSlideMotionType", "Slide"),
    ("CylindricalJointRotateMotionType", "Rotation"),
    ("CylindricalJointSlideMotionType", "Slide"),
    ("PinSlotJointRotateMotionType", "Rotation"),
    ("PinSlotJointSlideMotionType", "Slide"),
    ("PlanarJointRotateMotionType", "Rotation"),
    ("PlanarJointSlideOneMotionType", "Primary slide"),
    ("PlanarJointSlideTwoMotionType", "Secondary slide"),
    ("BallJointPitchMotionType", "Pitch"),
    ("BallJointYawMotionType", "Yaw"),
    ("BallJointRollMotionType", "Roll"),
)
_HEALTH_LABELS = (
    ("WarningFeatureHealthState", "warning"),
    ("ErrorFeatureHealthState", "error"),
)


def _labels(enum_name: str, pairs) -> dict:
    enum = getattr(adsk.fusion, enum_name, None)
    found = {}
    for member, label in pairs:
        value = getattr(enum, member, None)
        if value is not None:
            found[value] = label
    return found


_JOINT_TYPES = _labels("JointTypes", _JOINT_TYPE_LABELS)
_MOTION_TYPES = _labels("JointMotionTypes", _MOTION_LABELS)
_HEALTH = _labels("FeatureHealthStates", _HEALTH_LABELS)


class Refused(Exception):
    """An action that must not go ahead; the message is written for the user."""


class ScanStale(Exception):
    """The timeline changed under a scan, so its remaining indexes mean nothing."""


def _read(obj, name: str, default=None):
    """``obj.name``, or *default* when Fusion raises on it.

    Many of these properties raise instead of returning None when they do not
    apply (a suppressed joint's motion, a limit that is off).
    """
    try:
        return getattr(obj, name)
    except Exception:
        return default


def joint_type(joint) -> str:
    return _JOINT_TYPES.get(_read(_read(joint, "jointMotion"), "jointType"), "Unknown")


def _constraint_type(constraint) -> str:
    """``Align`` from ``adsk::fusion::AlignAssemblyConstraintDefinition``."""
    name = _read(_read(constraint, "definition"), "objectType", "") or ""
    return name.rsplit("::", 1)[-1].replace("AssemblyConstraintDefinition", "")


# ---------------------------------------------------------------------------
# Components a relationship acts on
# ---------------------------------------------------------------------------


def in_root_context(design, entity):
    """*entity* as seen from the root, which is what can be selected.

    The timeline returns relationships in their own component's context, and
    selecting one of those raises. The first instance stands for them all.
    """
    parent = _read(entity, "parentComponent")
    root = design.rootComponent
    if parent is None or parent == root:
        return entity
    occurrences = root.allOccurrencesByComponent(parent)
    if not occurrences or occurrences.count == 0:
        return entity
    return entity.createForAssemblyContext(occurrences.item(0)) or entity


def _ends(entity, kind: str) -> list:
    """The occurrences and bodies *entity* relates; None stands for the root."""
    if kind == model.CAPTURES:
        return []
    if kind == model.CONTACTS:
        return list(_read(entity, "occurencesAndBodies", None) or [])
    if kind == model.MOTION:
        joints = (_read(entity, "jointOne"), _read(entity, "jointTwo"))
        return [end for j in joints if j for end in _ends(j, model.JOINTS)]
    if _read(entity, "objectType") == "adsk::fusion::AssemblyConstraintSet":
        others = _read(entity, "secondaryOccurrences", None) or []
        return [_read(entity, "primaryOccurrence"), *others]
    return [_read(entity, "occurrenceOne"), _read(entity, "occurrenceTwo")]


def components_of(design, entity, kind: str) -> list[tuple[dict, object]]:
    """``({"name", "path"}, entity to select)`` for each end, without repeats."""
    found = {}
    for end in _ends(entity, kind):
        if end is None:
            if kind == model.MOTION:
                continue
            # An end on the root component itself has no occurrence.
            found.setdefault(
                "", ({"name": design.rootComponent.name, "path": ""}, None)
            )
            continue
        path = _read(end, "fullPathName")
        name = end.name
        if path is None:  # A body, in a contact set.
            owner = _read(end, "assemblyContext")
            path = _read(owner, "fullPathName", "") if owner else ""
            name = f"{name} ({owner.name})" if owner else name
            found.setdefault(f"{path}|{name}", ({"name": name, "path": path}, end))
            continue
        found.setdefault(path, ({"name": name, "path": path}, end))
    return list(found.values())


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------


# Collections of a component that hold what the tree lists.
_COMPONENT_COLLECTIONS = (
    ("assemblyConstraintSets", model.CONSTRAINTS),
    ("tangentRelationships", model.CONSTRAINTS),
    ("joints", model.JOINTS),
    ("asBuiltJoints", model.AS_BUILT),
    ("motionLinks", model.MOTION),
)


def _own_components(design) -> list:
    """The root and every component defined in this document, each once.

    Referenced components are not entered: their relationships are in the
    timeline of their own document, not this one's.
    """
    root = design.rootComponent
    found, seen = [root], {root.id}
    for component in found:  # Grows as it is walked: parents before children.
        for occurrence in component.occurrences:
            if occurrence.isReferencedComponent:
                continue
            child = occurrence.component
            if child.id not in seen:
                seen.add(child.id)
                found.append(child)
    return found


class Scanner:
    """Reads the relationships in slices, so Fusion stays responsive.

    Goes through the components' collections, not the timeline. They hold the
    same objects, and ``Timeline.item`` costs more the longer the timeline is
    (0.75 ms a call at 789 objects), which makes walking it quadratic.

    Call :meth:`step` from successive main-loop turns until :attr:`done`.
    """

    def __init__(self, design):
        started = time.perf_counter()
        self.design = design
        self.timeline = design.timeline
        self._timeline_count = self.timeline.count
        self._at_end = self.timeline.markerPosition == self._timeline_count
        self.done = False
        self.items: list[dict] = []
        self.entities: dict[str, tuple] = {}  # key -> (kind, entity)
        self._index = 0
        self._sources = [
            (kind, component, collection)
            for component in _own_components(design)
            for name, kind in _COMPONENT_COLLECTIONS
            if (collection := _read(component, name))
        ]
        root = design.rootComponent
        self._sources.append((model.CAPTURES, root, design.snapshots))
        if contact_sets := _read(design, "contactSets"):
            self._sources.append((model.CONTACTS, root, contact_sets))
        self.total = sum(collection.count for *_, collection in self._sources)
        self._pending = self._entities()
        self.elapsed = time.perf_counter() - started

    @property
    def index(self) -> int:
        return self._index

    def _entities(self):
        for kind, owner, collection in self._sources:
            for i in range(collection.count):
                yield kind, owner, i, collection.item(i)

    def step(self, budget: float) -> None:
        """Scan for about *budget* seconds. Raises ScanStale if it went stale."""
        started = time.perf_counter()
        if not self.timeline.isValid or self.timeline.count != self._timeline_count:
            raise ScanStale
        for kind, owner, nth, entity in self._pending:
            self._add(kind, owner, nth, entity)
            self._index += 1
            if time.perf_counter() - started >= budget:
                break
        else:
            self.done = True
        self.elapsed += time.perf_counter() - started

    def _add(self, kind: str, owner, nth: int, entity) -> None:
        try:
            item = summarize(
                self.design, kind, entity, owner, may_be_rolled_back=not self._at_end
            )
        except Exception:
            # One unreadable relationship must not cost the user the others.
            ptutil.handle_error("Assembly Relationships: could not read an object")
            return
        # Captures and contact sets have no token. Their place in the list, not
        # their name, stands in for one, so renaming does not lose the row.
        key = _read(entity, "entityToken") or f"{kind}:{nth}"
        item["key"] = key
        self.items.append(item)
        self.entities[key] = (kind, entity)


def summarize(design, kind: str, entity, owner, *, may_be_rolled_back: bool) -> dict:
    """One row of the tree.

    Every property read here costs more the longer the design is (0.1 ms each at
    500 relationships), so what the caller already knows is passed in.
    """
    detail = ""
    if kind in (model.JOINTS, model.AS_BUILT):
        detail = joint_type(entity)
    elif kind == model.CONSTRAINTS:
        children = _read(entity, "assemblyConstraints")
        if children is None:
            detail = "Tangent"
        else:
            types = [_constraint_type(children.item(i)) for i in range(children.count)]
            detail = ", ".join(dict.fromkeys(t for t in types if t))
    rolled_back = may_be_rolled_back and _read(
        _read(entity, "timelineObject"), "isRolledBack", False
    )
    return {
        "kind": kind,
        "name": entity.name,
        "detail": detail,
        "owner": "" if owner == design.rootComponent else owner.name,
        "suppressed": bool(_read(entity, "isSuppressed", False)),
        "rolledBack": bool(rolled_back),
        "health": _HEALTH.get(_read(entity, "healthState"), ""),
        "components": [c for c, _ in components_of(design, entity, kind)],
    }


# ---------------------------------------------------------------------------
# Rolling the timeline
# ---------------------------------------------------------------------------


@contextmanager
def rolled_to(design, timeline_object):
    """Run a block that moves the timeline marker, then put everything back.

    Yields a function: ``roll(before: bool)`` places the marker just before or
    just after *timeline_object*.
    """
    if design.snapshots.hasPendingSnapshot:
        raise Refused(
            "Components have been moved but not captured, and this step would "
            "discard those moves. Use Capture Position or Revert first."
        )
    timeline = design.timeline
    group = _read(timeline_object, "parentGroup")
    collapsed = bool(group and group.isCollapsed)
    if collapsed:
        group.isCollapsed = False
    # Read after opening the group: its members then count as positions.
    marker = timeline.markerPosition
    at_end = marker == timeline.count

    def roll(before: bool) -> None:
        if not timeline_object.rollTo(before):
            raise Refused("Fusion could not move the timeline to that point.")

    try:
        yield roll
    finally:
        if at_end:
            timeline.moveToEnd()
        else:
            timeline.markerPosition = marker
        if collapsed:
            group.isCollapsed = True


# ---------------------------------------------------------------------------
# Capture Position analysis
# ---------------------------------------------------------------------------


def _component_state(design) -> dict:
    """Position and grounding of every component this document places.

    Does not descend into referenced components: what is inside them is
    positioned by their own documents.
    """
    state = {}
    stack = [(design.rootComponent.occurrences, None)]
    while stack:
        occurrences, parent = stack.pop()
        for i in range(occurrences.count):
            occ = occurrences.item(i)
            if _read(_read(occ, "timelineObject"), "isRolledBack", False):
                continue
            path = occ.fullPathName
            if occ.isGrounded:
                grounding = model.PINNED
            elif _read(occ, "isGroundToParent", False):
                grounding = model.TO_PARENT
            else:
                grounding = model.FREE
            state[path] = {
                "name": path.replace("+", " / "),
                "parent": parent,
                "grounding": grounding,
                "matrix": tuple(occ.transform2.asArray()),
            }
            if not occ.isReferencedComponent:
                stack.append((occ.childOccurrences, path))
    return state


def _joint_state(joints: list[tuple]) -> dict:
    state = {}
    for key, name, components, joint in joints:
        if _read(_read(joint, "timelineObject"), "isRolledBack", False):
            continue
        kind = joint_type(joint)
        motion = _read(joint, "jointMotion")
        state[key] = {
            "name": name,
            "type": kind,
            "components": components,
            "locked": bool(_read(joint, "isLocked", False)),
            "values": {
                stem: _read(motion, f"{stem}Value")
                for stem, _, _ in model.JOINT_DOFS.get(kind, ())
            },
        }
    return state


def analyze_capture(scan: Scanner, key: str) -> dict:
    """Compare the assembly just before and just after a Capture Position."""
    design = scan.design
    snapshot = scan.entities[key][1]
    joints = [
        (item["key"], item["name"], item["components"], scan.entities[item["key"]][1])
        for item in scan.items
        if item["kind"] in (model.JOINTS, model.AS_BUILT)
    ]
    captures = [k for k, (kind, _) in scan.entities.items() if kind == model.CAPTURES]
    nth = captures.index(key)

    with rolled_to(design, snapshot.timelineObject) as roll:
        states = []
        for before in (True, False):
            roll(before)
            states.append(
                {"components": _component_state(design), "joints": _joint_state(joints)}
            )
        # Pinning is a step of its own, ahead of the capture it was done for, so
        # both states above already have it. Compare with the last capture.
        earlier = {}
        if nth:
            scan.entities[captures[nth - 1]][1].timelineObject.rollTo(False)
            earlier = _component_state(design)
    grounded_since = [
        path
        for path, now in states[0]["components"].items()
        if now["grounding"] == model.PINNED
        and earlier.get(path, {}).get("grounding") != model.PINNED
    ]
    return model.compare_states(*states, grounded_since)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


def formatter(design):
    """``fmt(value, "length"|"angle") -> str`` in the document's units."""
    units = design.unitsManager

    def fmt(value: float, unit: str) -> str:
        return units.formatValue(
            value, "deg" if unit == "angle" else units.defaultLengthUnits, -1, True
        )

    return fmt


def _parser(design):
    units = design.unitsManager

    def parse(text: str, unit: str) -> float:
        name = "deg" if unit == "angle" else units.defaultLengthUnits
        if not units.isValidExpression(text, name):
            raise Refused(f"'{text}' is not a valid value.")
        return units.evaluateExpression(text, name)

    return parse


class PropertyTable:
    """The property table of one relationship: what to show and how to set it.

    Each row is declared once with its getter and setter, so what the palette
    offers to edit and what an edit does cannot drift apart.
    """

    def __init__(self, design, entity, read_only: bool = False):
        self.design = design
        self.entity = entity
        self.sections: list[dict] = []
        self._setters: dict = {}
        self._read_only = read_only
        self._fmt = formatter(design)
        self._parse = _parser(design)

    def set(self, prop: str, value) -> None:
        setter = self._setters.get(prop)
        if setter is None:
            raise Refused("That property can no longer be edited.")
        setter(value)

    def section(self, title: str) -> None:
        self.sections.append({"title": title, "rows": []})

    def _row(self, label, kind, value, setter=None, note="") -> None:
        rows = self.sections[-1]["rows"]
        row = {"label": label, "type": kind, "value": value, "note": note}
        row["editable"] = setter is not None and not self._read_only
        if row["editable"]:
            # By label, not position: a table that gained a row while the user
            # was typing must not send the value to a neighbour.
            row["prop"] = f"{len(self.sections)}.{label}"
            self._setters[row["prop"]] = setter
        rows.append(row)

    def text(self, label, value) -> None:
        if value not in (None, ""):
            self._row(label, "text", str(value))

    def name(self) -> None:
        def rename(value):
            value = str(value).strip()
            if not value:
                raise Refused("A name cannot be empty.")
            self.entity.name = value

        self._row("Name", "input", self.entity.name, rename)

    def flag(self, label, obj, attr, *, rolled=False) -> None:
        """A checkbox. *rolled* marks one Fusion only accepts with the marker
        placed before the object."""
        value = _read(obj, attr)
        if value is None:
            return

        def assign(new):
            if not rolled:
                setattr(obj, attr, bool(new))
                return
            with rolled_to(self.design, self.entity.timelineObject) as roll:
                roll(True)
                setattr(obj, attr, bool(new))

        self._row(label, "bool", bool(value), assign)

    def parameter(self, label, parameter) -> None:
        if parameter is None:
            return
        expression = _read(parameter, "expression")
        if expression is None:
            return

        def assign(new):
            parameter.expression = str(new).strip()

        self._row(label, "input", expression, assign, _read(parameter, "name", ""))

    def number(self, label, obj, attr, unit, *, editable=True, note="") -> None:
        value = _read(obj, attr)
        if value is None:
            return

        def assign(new):
            setattr(obj, attr, self._parse(str(new).strip(), unit))

        text = self._fmt(value, unit)
        self._row(label, "input", text, assign if editable else None, note)

    def health(self) -> None:
        message = _read(self.entity, "errorOrWarningMessage")
        if message:
            self._row("Problem", "text", message)

    def limits(self, limits, unit) -> None:
        """Each limit is a switch; its value is offered only while it is on."""
        for label, stem in (
            ("Minimum", "minimum"),
            ("Maximum", "maximum"),
            ("Rest", "rest"),
        ):
            enabled = f"is{stem.capitalize()}ValueEnabled"
            self.flag(
                f"{label} limit" if stem != "rest" else "Rest position", limits, enabled
            )
            if _read(limits, enabled, False):
                self.number(label, limits, f"{stem}Value", unit)


def properties(design, kind: str, entity, rolled_back: bool) -> PropertyTable:
    """Build the property table for one relationship."""
    table = PropertyTable(design, entity, read_only=rolled_back)
    table.section("General")
    table.name()
    parent = _read(entity, "parentComponent")
    if parent is not None and parent != design.rootComponent:
        table.text("Defined in", parent.name)
    if kind in (model.JOINTS, model.AS_BUILT):
        _joint_rows(table, entity)
    elif kind == model.CONSTRAINTS:
        _constraint_rows(table, entity)
    elif kind == model.MOTION:
        _motion_rows(table, entity)
    elif kind == model.CONTACTS:
        table.flag("Suppressed", entity, "isSuppressed")
    if rolled_back:
        table.text("Status", "After the timeline marker, so read only")
    return table


def _joint_rows(table: PropertyTable, joint) -> None:
    kind = joint_type(joint)
    locked = bool(_read(joint, "isLocked", False))
    table.text("Type", kind)
    table.text("Degrees of freedom", model.dof_summary(kind, locked))
    table.flag("Locked", joint, "isLocked")
    table.flag("Suppressed", joint, "isSuppressed")
    table.flag("Visible", joint, "isLightBulbOn")
    table.health()

    # As-built joints have none of these.
    if _read(joint, "offset") is not None:
        table.section("Alignment")
        for label, attr in (
            ("Offset X", "offsetX"),
            ("Offset Y", "offsetY"),
            ("Offset Z", "offset"),
            ("Angle X", "angleX"),
            ("Angle Y", "angleY"),
            ("Angle Z", "angle"),
        ):
            table.parameter(label, _read(joint, attr))
        # Read only on purpose. The API wants the marker rolled back to set this,
        # and doing so corrupts Fusion's heap: a bare rollTo / isFlipped /
        # moveToEnd loop crashed 2707.1.38 on round 2. Constraints,
        # flipped the same way below, are fine.
        flipped = _read(joint, "isFlipped")
        if flipped is not None:
            table._row("Flipped", "bool", flipped, note="change it in Edit Joint")

    motion = _read(joint, "jointMotion")
    for stem, label, unit in model.JOINT_DOFS.get(kind, ()):
        table.section(label)
        # Fusion fails an internal check when a locked joint is driven.
        table.number(
            "Position",
            motion,
            f"{stem}Value",
            unit,
            editable=not locked,
            note="locked" if locked else "",
        )
        limits = _read(motion, f"{stem}Limits")
        if limits is not None:
            table.limits(limits, unit)


def _constraint_rows(table: PropertyTable, entity) -> None:
    table.flag("Suppressed", entity, "isSuppressed")
    table.flag("Visible", entity, "isLightBulbOn")
    table.health()
    children = _read(entity, "assemblyConstraints")
    for i in range(children.count if children else 0):
        constraint = children.item(i)
        definition = _read(constraint, "definition")
        table.section(f"{constraint.name}: {_constraint_type(constraint)}")
        table.flag("Suppressed", constraint, "isSuppressed")
        table.parameter("Offset", _read(definition, "offset"))
        table.parameter("Angle", _read(definition, "angle"))
        table.flag("Flipped", definition, "isFlipped", rolled=True)
        limits = _read(definition, "constraintLimits")
        if limits is None:
            continue
        for label, stem in (("Minimum", "minimum"), ("Maximum", "maximum")):
            enabled = f"is{label}ValueEnabled"
            table.flag(f"{label} limit", limits, enabled)
            if _read(limits, enabled, False):
                table.parameter(label, _read(limits, stem))


def _motion_rows(table: PropertyTable, link) -> None:
    table.flag("Reversed", link, "isReversed")
    table.flag("Suppressed", link, "isSuppressed")
    table.health()
    first = _read(link, "jointOne")
    # Null when both motions belong to the same joint.
    second = _read(link, "jointTwo") or first
    for title, joint, motion, value in (
        ("First motion", first, "motionOne", "valueOne"),
        ("Second motion", second, "motionTwo", "valueTwo"),
    ):
        table.section(title)
        table.text("Joint", _read(joint, "name"))
        table.text("Motion", _MOTION_TYPES.get(_read(link, motion)))
        table.parameter("Value", _read(link, value))
