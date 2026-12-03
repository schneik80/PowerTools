# Copyright (C) Industrial Machine Arts LLC WA, USA - All Rights Reserved
#
# This source code is protected under international copyright law.  All rights
# reserved and protected by the copyright holders.
#
# This file is confidential and only available to authorized individuals with the
# permission of the copyright holders.  If you encounter this file and do not have
# permission, please contact the copyright holders and delete this file.

"""Where a DataFile lives: hub, project, folder and path, each read on its own.

adsk-free and duck-typed. Fusion can hand back a readable ``DataFile`` whose
project it cannot resolve: on "Front Shock Shaft" (ADSKMVG91G2F5W, macOS,
production 2707.1.23, 2026-12-03) ``DataFile.parentProject`` and
``DataFolder.parentProject`` raised ``InternalValidationError : res`` and
``DataFolder.isRoot`` raised ``InternalValidationError : group``, while the
file's and the folder's own ``id`` and ``name`` read fine. The document was in
hub "A" while the Data Panel's active hub was "B". After a script had
enumerated ``app.data.dataHubs`` and each hub's ``dataProjects``, the folder's
``parentProject`` and ``isRoot`` resolved in the same session;
``DataFile.parentProject`` kept raising. Hence the folder fallback and the
*prime* hook. One failed read must
not cost the user every other identifier, so nothing here raises and a value
that could not be read is ``None`` -- never a guess taken from the Data Panel's
active hub or project, which may be a different one.
"""

UNAVAILABLE = "<i>unavailable - Fusion could not resolve it for this document</i>"

# A folder chain deeper than this is a cycle or a broken parent link.
MAX_DEPTH = 64


def _read(fn):
    """``fn()``, or None when the API raises."""
    try:
        return fn()
    except Exception:
        return None


def _project_of(data_file, folder):
    """The file's project, through the file and then through its folder."""
    project = _read(lambda: data_file.parentProject)
    if project is None and folder is not None:
        project = _read(lambda: folder.parentProject)
    return project


def read_location(data_file, prime=None) -> dict:
    """Hub, project, folder and path of *data_file*; unreadable values are None.

    *prime*, if given, is called once when the project does not resolve, and
    the read is then retried: the caller uses it to make Fusion load every
    hub's project list, which is what a document outside the active hub needs.

    ``hub`` is the DataHub object itself (the caller needs its ``mfgdmId``),
    everything else is a string. ``folder_is_root`` is True/False/None, and
    ``path_complete`` is False when the folder walk stopped before the root.
    """
    folder = _read(lambda: data_file.parentFolder)

    project = _project_of(data_file, folder)
    if project is None and prime is not None:
        _read(prime)
        project = _project_of(data_file, folder)
    hub = _read(lambda: project.parentHub) if project is not None else None

    file_name = _read(lambda: data_file.name)
    parts = [file_name or "?"]
    complete = folder is not None
    current = folder
    for _ in range(MAX_DEPTH):
        if current is None:
            complete = False
            break
        name = _read(lambda c=current: c.name)
        parts.insert(0, name or "?")
        is_root = _read(lambda c=current: c.isRoot)
        if is_root:
            break
        if is_root is None:
            complete = False
            break
        current = _read(lambda c=current: c.parentFolder)
    else:
        complete = False

    return {
        "hub": hub,
        "hub_name": _read(lambda: hub.name) if hub is not None else None,
        "hub_id": _read(lambda: hub.id) if hub is not None else None,
        "project_name": _read(lambda: project.name) if project is not None else None,
        "project_id": _read(lambda: project.id) if project is not None else None,
        "folder_name": _read(lambda: folder.name) if folder is not None else None,
        "folder_id": _read(lambda: folder.id) if folder is not None else None,
        "folder_is_root": _read(lambda: folder.isRoot) if folder is not None else None,
        "path": " / ".join(parts),
        "path_complete": complete,
    }


def incomplete(location: dict) -> bool:
    """True when any part of the location could not be read."""
    return (
        location["hub"] is None
        or location["project_id"] is None
        or location["folder_id"] is None
        or not location["path_complete"]
    )


def shown(value) -> str:
    """*value* for the dialog, or the standard "unavailable" text."""
    return UNAVAILABLE if value is None else str(value)
