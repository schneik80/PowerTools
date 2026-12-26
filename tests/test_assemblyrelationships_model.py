"""Unit tests for ``commands/assemblyrelationships/model.py``.

The Capture Position comparison is the part worth pinning: every mistake in it
(a carried child listed as moved, grounding missed because Fusion records it as
its own timeline object, a tiny turn rounded to nothing) reads as a correct
answer about the wrong thing.
"""

import math

import pytest
from PowerTools.commands.assemblyrelationships import model


def _matrix(x=0.0, y=0.0, z=0.0, turn=0.0):
    c, s = math.cos(turn), math.sin(turn)
    return (c, -s, 0, x, s, c, 0, y, 0, 0, 1, z, 0, 0, 0, 1)


def _part(name, matrix=model.IDENTITY, grounding=model.FREE, parent=None):
    return {"name": name, "matrix": matrix, "grounding": grounding, "parent": parent}


def _joint(name, kind="Revolute", locked=False, components=(), **values):
    return {
        "name": name,
        "type": kind,
        "locked": locked,
        "values": values,
        "components": list(components),
    }


def _state(components=None, joints=None):
    return {"components": components or {}, "joints": joints or {}}


def _fmt(value, unit):
    return f"{math.degrees(value):.1f} deg" if unit == "angle" else f"{value * 10:g} mm"


# --- Collections --------------------------------------------------------------


def test_empty_collections_are_dropped_and_order_is_fixed():
    items = [
        {"kind": model.CONTACTS, "id": "a"},
        {"kind": model.JOINTS, "id": "b"},
        {"kind": model.JOINTS, "id": "c"},
    ]
    tree = model.build_tree(items)
    assert [g["key"] for g in tree] == [model.JOINTS, model.CONTACTS]
    assert [i["id"] for i in tree[0]["items"]] == ["b", "c"]


# --- Degrees of freedom -------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "count"),
    [
        ("Rigid", 0),
        ("Revolute", 1),
        ("Slider", 1),
        ("Cylindrical", 2),
        ("Pin-Slot", 2),
        ("Planar", 3),
        ("Ball", 3),
    ],
)
def test_dof_counts(kind, count):
    assert model.dof_summary(kind).startswith(str(count))


def test_locked_joint_has_no_freedom_and_says_what_is_held():
    assert model.dof_summary("Slider", locked=True) == "0 (locked: Slide)"
    assert model.dof_summary("Inferred") == "Unknown"


# --- Progress -----------------------------------------------------------------


def test_small_scan_shows_no_progress_and_a_huge_one_does():
    assert not model.should_show_progress(0)
    assert not model.should_show_progress(900)
    assert model.should_show_progress(1_000)


def test_estimate_matches_the_measured_runs():
    assert model.estimate_seconds(241) == pytest.approx(0.080, rel=0.1)
    assert model.estimate_seconds(484) == pytest.approx(0.285, rel=0.1)


def test_live_rate_overrides_the_measured_one():
    total = 100
    assert not model.should_show_progress(total)
    assert model.should_show_progress(total, done=10, elapsed=1.0)
    assert model.estimate_seconds(total, done=10, elapsed=1.0) == pytest.approx(10.0)


# --- Movement -----------------------------------------------------------------


def test_movement_measures_distance_and_turn():
    distance, angle = model.movement(_matrix(), _matrix(3, 4, 0, turn=0.5))
    assert distance == pytest.approx(5.0)
    assert angle == pytest.approx(0.5)


@pytest.mark.parametrize("turn", [1e-4, math.pi])
def test_turn_is_exact_at_both_ends_of_the_range(turn):
    assert model.movement(_matrix(), _matrix(turn=turn))[1] == pytest.approx(turn)


def test_relative_matrix_undoes_the_parent():
    parent = _matrix(5, 1, 0, turn=0.7)
    assert model.relative_matrix(parent, parent) == pytest.approx(model.IDENTITY)


# --- Captures -----------------------------------------------------------------


def test_child_carried_by_its_parent_is_not_reported():
    before = {
        "Sub:1": _part("Sub:1", _matrix()),
        "Sub:1+Kid:1": _part("Kid:1", _matrix(5), parent="Sub:1"),
    }
    # The parent turns a quarter about the origin and takes the child with it.
    quarter = math.pi / 2
    after = {
        "Sub:1": _part("Sub:1", _matrix(turn=quarter)),
        "Sub:1+Kid:1": _part("Kid:1", _matrix(0, 5, turn=quarter), parent="Sub:1"),
    }
    diff = model.compare_states(_state(before), _state(after), [])
    assert [m["path"] for m in diff["moved"]] == ["Sub:1"]


def test_child_moved_inside_a_still_parent_is_reported():
    before = {"S": _part("S"), "S+K": _part("K", _matrix(5), parent="S")}
    after = {"S": _part("S"), "S+K": _part("K", _matrix(7), parent="S")}
    moved = model.compare_states(_state(before), _state(after), [])["moved"]
    assert [(m["path"], m["distance"]) for m in moved] == [("S+K", pytest.approx(2.0))]


def test_solver_noise_is_not_a_move():
    before = {"A": _part("A", _matrix(1))}
    after = {"A": _part("A", _matrix(1 + 1e-9, turn=1e-9))}
    assert model.compare_states(_state(before), _state(after), [])["moved"] == []


def test_grounding_recorded_ahead_of_the_capture_is_still_reported():
    # Fusion adds a Pin to the timeline before the capture, so both states
    # already agree that the component is grounded.
    parts = {
        "A": _part("A", grounding=model.PINNED),
        "B": _part("B", grounding=model.PINNED),
    }
    diff = model.compare_states(_state(parts), _state(parts), ["A"])
    assert [c["name"] for c in diff["grounding"]] == ["A"]
    assert [c["name"] for c in diff["groundedNow"]] == ["A", "B"]


def test_unpinned_component_is_reported_as_ungrounded():
    parts = {"A": _part("A")}
    diff = model.compare_states(_state(parts), _state(parts), ["A", "gone"])
    assert [(c["name"], c["grounding"]) for c in diff["grounding"]] == [("A", "")]


def test_ground_to_parent_is_told_apart_from_a_pin():
    before = _state({"A": _part("A", grounding=model.PINNED)})
    after = _state({"A": _part("A", grounding=model.TO_PARENT)})
    diff = model.compare_states(before, after, [])
    rows = model.capture_sections(diff, _fmt)[0]["rows"]
    assert [r["value"] for r in rows] == ["Grounded to parent"]


def test_joint_lock_and_value_changes():
    before = {"1": _joint("Rev", rotation=0.0), "2": _joint("Sl", "Slider", slide=1.0)}
    after = {
        "1": _joint("Rev", rotation=0.5),
        "2": _joint("Sl", "Slider", locked=True, slide=1.0),
    }
    diff = model.compare_states(_state(joints=before), _state(joints=after), [])
    rev, slider = diff["joints"]
    assert (rev["lock"], rev["values"][0]["after"]) == (None, 0.5)
    assert (slider["lock"], slider["values"]) == ("locked", [])
    assert [j["name"] for j in diff["lockedNow"]] == ["Sl"]


def test_joint_that_did_not_exist_before_is_not_a_change():
    after = {"1": _joint("Rev", rotation=0.5)}
    diff = model.compare_states(_state(), _state(joints=after), [])
    assert diff["joints"] == []


def test_affected_paths_are_unique_and_include_joint_components():
    ends = [{"name": "A", "path": "A"}, {"name": "B", "path": "B"}, {"name": "?"}]
    before = _state({"A": _part("A")}, {"1": _joint("R", components=ends, rotation=0)})
    after = _state(
        {"A": _part("A", _matrix(1))}, {"1": _joint("R", components=ends, rotation=1)}
    )
    diff = model.compare_states(before, after, [])
    assert model.affected_paths(diff) == ["A", "B"]


def test_sections_say_none_rather_than_disappear():
    diff = model.compare_states(_state(), _state(), [])
    sections = model.capture_sections(diff, _fmt)
    assert len(sections) == 4
    assert all(s["empty"] == "None" for s in sections)


def test_sections_describe_each_change():
    before = _state({"A": _part("A")}, {"1": _joint("Sl", "Slider", slide=1.0)})
    after = _state(
        {"A": _part("A", _matrix(0.5, turn=0.1), grounding=model.PINNED)},
        {"1": _joint("Sl", "Slider", locked=True, slide=2.0)},
    )
    diff = model.compare_states(before, after, [])
    text = {
        s["title"]: [(r["label"], r["value"]) for r in s["rows"]]
        for s in model.capture_sections(diff, _fmt)
    }
    assert text["Grounding changed"] == [("A", "Grounded (pinned)")]
    assert text["Components moved"] == [("A", "5 mm, turned 5.7 deg")]
    assert text["Joints changed"] == [
        ("Sl", "Locked, degrees of freedom 0 (locked: Slide)"),
        ("Sl slide", "10 mm → 20 mm"),
    ]
    assert text["Held at this capture"] == [
        ("A", "Grounded (pinned)"),
        ("Sl", "Locked joint"),
    ]
