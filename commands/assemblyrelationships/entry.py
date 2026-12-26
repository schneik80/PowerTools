# Copyright (C) Industrial Machine Arts LLC WA, USA - All Rights Reserved
#
# This source code is protected under international copyright law.  All rights
# reserved and protected by the copyright holders.
#
# This file is confidential and only available to authorized individuals with the
# permission of the copyright holders.  If you encounter this file and do not have
# permission, please contact the copyright holders and delete this file.

"""Assembly Relationships: a palette over the active document's relationships.

All Fusion work happens in one place, :func:`_work`, on a later main-loop turn
reached by ``threading.Timer`` -> custom event. Page messages, document events
and the scan's own slices only queue work and schedule that turn, so nothing
reads the model from inside an application event or rolls the timeline from
inside a page message.
"""

import json
import os
import sys
import threading

import adsk.core
import adsk.fusion

from ... import config
from ...lib import ptAddInUtils as ptutil
from .. import _ui_bootstrap
from . import model, relations

app = adsk.core.Application.get()
ui = app.userInterface

CMD_NAME = "Assembly Relationships"
CMD_ID = "PTAT_assemblyrelationships"
CMD_Description = (
    "List the constraints, joints, capture positions, motion relationships and "
    "contact sets defined in the active document, highlight what each one "
    "affects, and edit its properties."
)
IS_PROMOTED = False

PALETTE_ID = config.assembly_relationships_palette_id
PALETTE_NAME = "Assembly Relationships"
PALETTE_DOCKING = adsk.core.PaletteDockingStates.PaletteDockStateRight
PALETTE_WIDTH = 320
PALETTE_HEIGHT = 720

ICON_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "")
_HTML_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "resources", "html"
)
PALETTE_URL = os.path.join(_HTML_DIR, "index.html").replace("\\", "/")
INIT_JS_PATH = os.path.join(_HTML_DIR, "init.js")

_WORK_EVENT_ID = "PTAT_assemblyrelationships_work"
_WORK_DELAY_SECONDS = 0.05
# Between two slices of a scan: long enough for Fusion to handle input.
_SLICE_DELAY_SECONDS = 0.01
_SLICE_SECONDS = 0.1

# Rescan after any command only while a whole scan costs less than this. Beyond
# it, only a change in the timeline's length or marker triggers one.
_CHEAP_SCAN_SECONDS = 0.1

# Analyzing a capture rolls the timeline. Up to this timeline length it is done as soon
# as a capture is selected; beyond it the user asks for it.
_AUTO_ANALYZE_MAX_OBJECTS = 500

_IDLE_COMMANDS = ("", "SelectCommand")
# Commands that end constantly and never change a relationship.
_IGNORED_COMMANDS = ("SelectCommand", "PanCommand", "ZoomCommand", "FreeOrbitCommand")

local_handlers: list = []

_work_handler = None
_timer = None
_queue: list[tuple[str, dict]] = []

_scan = None  # The Scanner being stepped, or the last finished one.
_analyses: dict[str, dict] = {}  # capture key -> comparison
# What the page shows; also what init.js and the load handshake carry.
_state: dict = {}
_signature = None
# Set by document events. Until the rescan it triggers has replaced ``_scan``,
# its handles belong to a document that may be gone, so nothing may use them.
_stale = False


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def start():
    global _work_handler

    cmd_def = ui.commandDefinitions.itemById(CMD_ID)
    if cmd_def is None:
        cmd_def = ui.commandDefinitions.addButtonDefinition(
            CMD_ID, CMD_NAME, CMD_Description, ICON_FOLDER
        )
    ptutil.add_handler(cmd_def.commandCreated, command_created)

    panel = _ui_bootstrap.get_power_tools_panel()
    if panel and panel.controls.itemById(CMD_ID) is None:
        control = panel.controls.addCommand(cmd_def)
        control.isPromoted = IS_PROMOTED

    try:
        app.unregisterCustomEvent(_WORK_EVENT_ID)
    except Exception:
        pass
    _work_handler = _WorkHandler()
    app.registerCustomEvent(_WORK_EVENT_ID).add(_work_handler)

    for event in (app.documentActivated, app.documentClosed):
        ptutil.add_handler(
            event, application_document_changed, local_handlers=local_handlers
        )
    ptutil.add_handler(
        ui.commandTerminated, application_command_ended, local_handlers=local_handlers
    )


def stop():
    global _work_handler, local_handlers

    _close()
    palette = ui.palettes.itemById(PALETTE_ID)
    if palette:
        palette.deleteMe()
    try:
        app.unregisterCustomEvent(_WORK_EVENT_ID)
    except Exception:
        pass
    _work_handler = None
    local_handlers = []

    panel = _ui_bootstrap.get_power_tools_panel()
    if panel:
        control = panel.controls.itemById(CMD_ID)
        if control:
            control.deleteMe()
    command_definition = ui.commandDefinitions.itemById(CMD_ID)
    if command_definition:
        command_definition.deleteMe()


def command_created(args: adsk.core.CommandCreatedEventArgs):
    """Queue the palette. No inputs, so nothing here may wait for ``execute``."""
    ptutil.log(f"{CMD_NAME} Command Created Event")
    if ptutil.require_document(CMD_NAME, "design") is None:
        return
    _enqueue("open")


def _close() -> None:
    """Forget everything the palette was showing."""
    global _scan, _state, _signature, _timer
    if _timer is not None:
        _timer.cancel()
        _timer = None
    _queue.clear()
    _analyses.clear()
    _scan, _state, _signature = None, {}, None


# ---------------------------------------------------------------------------
# Events: queue and leave
# ---------------------------------------------------------------------------


def _palette():
    palette = ui.palettes.itemById(PALETTE_ID)
    return palette if palette is not None and palette.isValid else None


def application_document_changed(args: adsk.core.DocumentEventArgs):
    """A document was activated or closed. Reads nothing from it (lessons.md)."""
    global _stale
    if _state:
        _stale = True
        _enqueue("rescan")


def application_command_ended(args: adsk.core.ApplicationCommandEventArgs):
    """Any command ended, so a relationship may have been added or edited."""
    if _state and args.commandId not in _IGNORED_COMMANDS:
        _enqueue("check")


def _palette_closed(args: adsk.core.UserInterfaceGeneralEventArgs):
    ptutil.log(f"{CMD_NAME}: palette closed.")
    _close()


def _palette_incoming(args: adsk.core.HTMLEventArgs):
    if args.action == "response":
        return  # The browser acknowledging a sendInfoToHTML.
    ptutil.log(f"{CMD_NAME}: page sent {args.action}")
    try:
        payload = json.loads(args.data) if args.data else {}
    except ValueError:
        payload = {}
    _enqueue(args.action, payload if isinstance(payload, dict) else {})


def _enqueue(action: str, payload: dict | None = None) -> None:
    # A burst of commands or tab switches needs one rescan, not one each.
    if payload is None and (action, {}) in _queue:
        return
    _queue.append((action, payload or {}))
    _schedule(_WORK_DELAY_SECONDS)


def _schedule(delay: float) -> None:
    global _timer
    if _timer is not None:
        _timer.cancel()
    _timer = threading.Timer(delay, _fire)
    _timer.daemon = True
    _timer.start()


def _fire() -> None:
    """Timer thread: may touch nothing but fireCustomEvent."""
    try:
        app.fireCustomEvent(_WORK_EVENT_ID)
    except Exception:
        pass


class _WorkHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            _work()
        except Exception:
            ptutil.handle_error(CMD_NAME)
            _push("setError", {"message": "Something went wrong. Try Refresh."})


# ---------------------------------------------------------------------------
# Work: one main-loop turn
# ---------------------------------------------------------------------------


def _work() -> None:
    """Handle everything queued, then one slice of any scan in progress."""
    waiting = []
    while _queue:
        action, payload = _queue.pop(0)
        if action in _NEEDS_SCAN and _scan is not None and not _scan.done:
            # A click or edit that lands during a rescan waits for it; dropping
            # it would put the old value back without a word.
            waiting.append((action, payload))
            continue
        handler = _ACTIONS.get(action)
        if handler is None:
            ptutil.log(f"{CMD_NAME}: unknown action {action}")
            continue
        try:
            handler(payload)
        except relations.Refused as refusal:
            _push("setError", {"message": str(refusal)})
        except Exception as error:
            ptutil.handle_error(f"{CMD_NAME}: {action}")
            _push("setError", {"message": _friendly(error)})
    if _scan is not None and not _scan.done:
        _continue_scan(_SLICE_SECONDS)
    if waiting:
        _queue[:0] = waiting
        _schedule(_SLICE_DELAY_SECONDS)


def _friendly(error: Exception) -> str:
    """Fusion's own sentence from ``RuntimeError: 3 : Expression is invalid.``"""
    text = str(error).rsplit(" : ", 1)[-1].strip()
    if not text or "InternalValidationError" in str(error):
        return "Fusion did not accept that change."
    return text


def _active_design():
    if not ptutil.is_user_document(app.activeDocument):
        return None
    return adsk.fusion.Design.cast(app.activeProduct)


def _begin_scan() -> None:
    """Point ``_scan`` at the active design, or say why there is nothing to scan."""
    global _scan, _stale, _signature
    previous, was_stale = _signature, _stale
    _stale = False
    _scan, _signature = None, None
    design = _active_design()
    if design is None:
        _show({"message": "Open a design to see its relationships."})
        return
    if design.designType != adsk.fusion.DesignTypes.ParametricDesignType:
        _show(
            {
                "message": "This design does not capture design history, so it "
                "has no timeline to list relationships from."
            }
        )
        return
    _scan = relations.Scanner(design)
    _signature = _timeline_signature(design)
    if was_stale or _signature != previous:
        _analyses.clear()


def _timeline_signature(design) -> tuple:
    timeline = design.timeline
    return timeline.count, timeline.markerPosition, design.contactSets.count


def _continue_scan(budget: float) -> None:
    """Run one slice; show the result, or progress if it will take a while."""
    try:
        _scan.step(budget)
    except relations.ScanStale:
        ptutil.log(f"{CMD_NAME}: the timeline changed during the scan, restarting.")
        _begin_scan()
        if _scan is not None:
            _schedule(_WORK_DELAY_SECONDS)
        return
    if not _scan.done:
        if model.should_show_progress(_scan.total, _scan.index, _scan.elapsed):
            _progress()
        _schedule(_SLICE_DELAY_SECONDS)
        return
    ptutil.log(
        f"{CMD_NAME}: scanned {len(_scan.items)} relationships "
        f"in {_scan.elapsed * 1000:.1f} ms"
    )
    _show({"tree": model.build_tree(_scan.items)})
    # Values change without the tree changing, so the page asks again for the
    # row it is showing.
    _push("scanned", {})


def _progress() -> None:
    _state["progress"] = {"done": _scan.index, "total": _scan.total}
    _push("setProgress", _state["progress"])


def _show(content: dict) -> None:
    """Make *content* what the palette shows, repainting only on a change."""
    global _state
    state = {"theme": _theme_str(), **content}
    if state == _state:
        return
    _state = state
    _push("setState", state)


# --- Actions ----------------------------------------------------------------


def _action_open(_payload: dict) -> None:
    """Show the palette: refreshed if it is open, otherwise created filled in."""
    global _state
    _begin_scan()
    if _palette() is not None and _state:
        _palette().isVisible = True
        return
    if _scan is not None:
        # A short scan finishes here and is painted with the page; a long one
        # opens on its progress bar and carries on in later turns.
        slow = model.should_show_progress(_scan.total)
        _continue_scan(_SLICE_SECONDS if slow else model.PROGRESS_THRESHOLD_SECONDS)
        if _scan is not None and not _scan.done:
            _state = {
                "theme": _theme_str(),
                "progress": {"done": _scan.index, "total": _scan.total},
            }
    _create_palette()


def _action_rescan(_payload: dict) -> None:
    if _state:
        _begin_scan()


def _action_check(_payload: dict) -> None:
    """After a command: rescan if that is cheap or the timeline has changed."""
    if _scan is None or not _scan.done or _stale:
        return
    design = _active_design()
    if design is None:
        return
    if _scan.elapsed < _CHEAP_SCAN_SECONDS or _timeline_signature(design) != _signature:
        _begin_scan()


def _action_ready(_payload: dict) -> None:
    """The page loaded. Fusion may have served it a cached init.js."""
    _push("setState", _state)


def _action_select(payload: dict) -> None:
    key, component = payload.get("key", ""), payload.get("component")
    if _entity(key) is None:
        return
    if component is None and key not in _analyses and _may_auto_analyze(key):
        _analyze(key)
    _highlight(key, component)
    if component is None:
        _push_properties(key)


def _action_describe(payload: dict) -> None:
    """Re-send a row's properties without touching the user's selection."""
    key = payload.get("key", "")
    if _entity(key) is not None:
        _push_properties(key)


def _action_analyze(payload: dict) -> None:
    key = payload.get("key", "")
    if _entity(key) is None:
        return
    _require_idle()
    _analyze(key)
    _highlight(key)
    _push_properties(key)


def _action_edit(payload: dict) -> None:
    key = payload.get("key", "")
    found = _entity(key)
    if found is None:
        return
    kind, entity = found
    try:
        _require_idle()
        table = relations.properties(_scan.design, kind, entity, _rolled_back(entity))
        table.set(payload.get("prop", ""), payload.get("value"))
        # Any edit can move components, which a stored comparison predates.
        _analyses.clear()
    finally:
        # Shown again even after a failure, or the page would keep the value
        # Fusion refused.
        _push_properties(key)
    _highlight(key)  # The recompute cleared the selection.
    _enqueue("rescan")


_ACTIONS = {
    "open": _action_open,
    "rescan": _action_rescan,
    "refresh": _action_rescan,
    "check": _action_check,
    "htmlReady": _action_ready,
    "select": _action_select,
    "describe": _action_describe,
    "analyze": _action_analyze,
    "edit": _action_edit,
}

_NEEDS_SCAN = {"select", "describe", "analyze", "edit"}


# --- Helpers ----------------------------------------------------------------


def _entity(key: str):
    """``(kind, entity)`` for a row, or None after asking for a rescan."""
    if _scan is None or not _scan.done or _stale:
        return None  # The scan under way repaints the page when it finishes.
    found = _scan.entities.get(key)
    if found is None or not found[1].isValid:
        _enqueue("rescan")
        return None
    return found[0], found[1]


def _rolled_back(entity) -> bool:
    try:
        return entity.timelineObject.isRolledBack
    except Exception:
        return False  # Contact sets have no timeline object.


def _is_idle() -> bool:
    return (ui.activeCommand or "") in _IDLE_COMMANDS


def _require_idle() -> None:
    if not _is_idle():
        raise relations.Refused("Finish or cancel the current command first.")


def _may_auto_analyze(key: str) -> bool:
    return (
        _scan.entities[key][0] == model.CAPTURES
        and _is_idle()
        and _signature[0] <= _AUTO_ANALYZE_MAX_OBJECTS
        and not _scan.design.snapshots.hasPendingSnapshot
    )


def _analyze(key: str) -> None:
    with ptutil.perf_timer("assemblyrelationships.analyze"):
        _analyses[key] = relations.analyze_capture(_scan, key)


def _push_properties(key: str) -> None:
    kind, entity = _scan.entities[key]
    table = relations.properties(_scan.design, kind, entity, _rolled_back(entity))
    sections = table.sections
    result = {"key": key, "sections": sections}
    if kind == model.CAPTURES:
        diff = _analyses.get(key)
        if diff is None:
            result["analyze"] = True
        else:
            sections.extend(
                model.capture_sections(diff, relations.formatter(_scan.design))
            )
            result["components"] = [
                {"name": path.replace("+", " / "), "path": path}
                for path in model.affected_paths(diff)
            ]
    _push("setProperties", result)


def _highlight(key: str, component: int | None = None) -> None:
    """Select a row's relationship and components, or just one component.

    Selecting is what highlights in the graphics, the browser and the timeline
    together. Fusion does not accept an AssemblyConstraintSet as a selection, so
    for those only the components light up; there is no supported way round it
    (docs/arch/Assembly Relationships.md).
    """
    selections = ui.activeSelections
    if selections is None or not _is_idle():
        return
    kind, entity = _scan.entities[key]
    if kind == model.CAPTURES:
        diff = _analyses.get(key)
        ends = _occurrences_at(model.affected_paths(diff) if diff else [])
    else:
        found = relations.components_of(_scan.design, _in_root(entity), kind)
        ends = [end for _, end in found]
    if component is not None:
        targets = ends[component : component + 1]
    else:
        targets = [_in_root(entity), *ends]
        if kind == model.MOTION:
            targets += [_in_root(entity.jointOne), _in_root(entity.jointTwo)]
    selections.clear()
    for target in targets:
        if target is None:
            continue
        try:
            selections.add(target)
        except Exception as error:
            ptutil.log(f"{CMD_NAME}: {target.objectType} not selectable: {error}")


def _in_root(entity):
    if entity is None:
        return None
    return relations.in_root_context(_scan.design, entity)


def _occurrences_at(paths: list[str]) -> list:
    """The occurrence at each full path, or None where there is no longer one."""
    found = []
    for path in paths:
        occurrences, occurrence, so_far = (
            _scan.design.rootComponent.occurrences,
            None,
            "",
        )
        for name in path.split("+"):
            so_far = f"{so_far}+{name}" if so_far else name
            occurrence = next(
                (o for o in occurrences if o.fullPathName == so_far), None
            )
            if occurrence is None:
                break
            occurrences = occurrence.childOccurrences
        found.append(occurrence)
    return found


# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------


def _create_palette() -> None:
    """Create the palette with its whole state already in init.js."""
    existing = ui.palettes.itemById(PALETTE_ID)
    if existing is not None:
        existing.deleteMe()
    _write_init_js(_state)
    palette = ui.palettes.add(
        id=PALETTE_ID,
        name=PALETTE_NAME,
        htmlFileURL=PALETTE_URL,
        isVisible=True,
        showCloseButton=True,
        isResizable=True,
        width=PALETTE_WIDTH,
        height=PALETTE_HEIGHT,
        useNewWebBrowser=True,
    )
    ptutil.add_handler(palette.closed, _palette_closed)
    ptutil.add_handler(palette.incomingFromHTML, _palette_incoming)
    if palette.dockingState == adsk.core.PaletteDockingStates.PaletteDockStateFloating:
        palette.dockingState = PALETTE_DOCKING
    palette.isVisible = True


def _push(action: str, payload: dict) -> None:
    palette = _palette()
    if palette is None:
        return
    try:
        palette.sendInfoToHTML(action, json.dumps(payload))
    except Exception as error:
        ptutil.log(f"{CMD_NAME}: could not send {action}: {error}")


def _write_init_js(state: dict) -> None:
    """The page's first paint. Generated and git-ignored."""
    try:
        with open(INIT_JS_PATH, "w", encoding="utf-8") as fh:
            fh.write(f"window.__ptInit = {json.dumps(state)};\n")
    except OSError as error:
        ptutil.log(f"{CMD_NAME}: could not write init.js: {error}")


def _theme_str() -> str:
    """Fusion's UI theme as "dark" or "light", resolving "match device"."""
    themes = adsk.core.UserInterfaceThemes
    theme = app.preferences.generalPreferences.userInterfaceTheme
    if theme == themes.DeviceUserInterfaceTheme:
        return "dark" if _os_is_dark() else "light"
    if theme in (
        themes.DarkBlueUserInterfaceTheme,
        themes.DarkGrayUserInterfaceTheme,
    ):
        return "dark"
    return "light"


def _os_is_dark() -> bool:
    """Best-effort OS dark-mode detection (for the "match device" theme)."""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return val == 0
        except Exception:
            return True
    if sys.platform == "darwin":
        try:
            import subprocess

            out = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            return out.stdout.strip() == "Dark"
        except Exception:
            return True
    return True
