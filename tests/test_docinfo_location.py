"""Document Information's hub / project / folder reads, one failure at a time.

``commands/docinfo/location.py`` exists because Fusion handed back a readable
``DataFile`` whose project it could not resolve. The broken fixture is the
shape probed with the Fusion MCP on ADSKMVG91G2F5W (macOS, production
2707.1.23, 2026-12-03) for "Front Shock Shaft": the file's and folder's own
``id`` / ``name`` read, while ``parentProject`` raised
``InternalValidationError : res`` and ``DataFolder.isRoot`` raised
``InternalValidationError : group``.
"""

from PowerTools.commands.docinfo import location


class _Raises:
    """Attribute access raises like a failing Fusion property, unless given."""

    def __init__(self, error="2 : InternalValidationError : res", **values):
        self.__dict__["_error"] = error
        self.__dict__.update(values)

    def __getattr__(self, name):
        raise RuntimeError(self._error)


class _Obj:
    def __init__(self, **values):
        self.__dict__.update(values)


def _healthy():
    hub = _Obj(name="IMA", id="a.hub", mfgdmId="urn:adsk.ace:prod.scope:x")
    project = _Obj(name="Buggy", id="a.project", parentHub=hub)
    root = _Obj(name="Buggy", id="f.root", isRoot=True, parentProject=project)
    mid = _Obj(
        name="Shocks",
        id="f.mid",
        isRoot=False,
        parentFolder=root,
        parentProject=project,
    )
    leaf = _Obj(
        name="Front", id="f.leaf", isRoot=False, parentFolder=mid, parentProject=project
    )
    return _Obj(name="Shaft", parentFolder=leaf, parentProject=project), hub


def test_healthy_file_reads_everything():
    data_file, hub = _healthy()
    where = location.read_location(data_file)
    assert where["hub"] is hub
    assert (where["hub_name"], where["hub_id"]) == ("IMA", "a.hub")
    assert (where["project_name"], where["project_id"]) == ("Buggy", "a.project")
    assert (where["folder_name"], where["folder_id"]) == ("Front", "f.leaf")
    assert where["folder_is_root"] is False
    assert where["path"] == "Buggy / Shocks / Front / Shaft"
    assert where["path_complete"] is True
    assert location.incomplete(where) is False


def test_file_in_project_root():
    hub = _Obj(name="IMA", id="a.hub")
    project = _Obj(name="Buggy", id="a.project", parentHub=hub)
    root = _Obj(name="Buggy", id="f.root", isRoot=True)
    where = location.read_location(
        _Obj(name="Shaft", parentFolder=root, parentProject=project)
    )
    assert where["folder_is_root"] is True
    assert where["path"] == "Buggy / Shaft"
    assert location.incomplete(where) is False


def test_unresolvable_project_keeps_what_fusion_did_return():
    # The recorded failure: folder id/name read, project and isRoot raise.
    folder = _Raises(name="4WD Buggy", id="urn:adsk.wipprod:fs.folder:co.0-Fvm")
    data_file = _Raises(name="Front Shock Shaft", parentFolder=folder)
    where = location.read_location(data_file)
    assert where["hub"] is None
    assert where["hub_name"] is None and where["hub_id"] is None
    assert where["project_name"] is None and where["project_id"] is None
    assert where["folder_name"] == "4WD Buggy"
    assert where["folder_id"] == "urn:adsk.wipprod:fs.folder:co.0-Fvm"
    assert where["folder_is_root"] is None
    assert where["path"] == "4WD Buggy / Front Shock Shaft"
    assert where["path_complete"] is False
    assert location.incomplete(where) is True


def test_project_falls_back_to_the_folder():
    hub = _Obj(name="IMA", id="a.hub")
    project = _Obj(name="Buggy", id="a.project", parentHub=hub)
    root = _Obj(name="Buggy", id="f.root", isRoot=True, parentProject=project)
    where = location.read_location(_Raises(name="Shaft", parentFolder=root))
    assert where["project_id"] == "a.project"
    assert where["hub"] is hub
    assert location.incomplete(where) is False


def test_prime_runs_once_and_only_when_the_project_is_missing():
    hub = _Obj(name="A", id="a.hub")
    project = _Obj(name="Buggy", id="a.project", parentHub=hub)
    folder = _Raises(name="4WD Buggy", id="f.root")
    calls = []

    def prime():
        calls.append(1)
        # What enumerating the hubs did live: the folder's reads start working.
        folder.__dict__.update(parentProject=project, isRoot=True)

    where = location.read_location(
        _Raises(name="Shaft", parentFolder=folder), prime=prime
    )
    assert calls == [1]
    assert where["project_id"] == "a.project"
    assert where["folder_is_root"] is True
    assert location.incomplete(where) is False

    data_file, _hub = _healthy()
    location.read_location(data_file, prime=prime)
    assert calls == [1]


def test_failing_prime_is_swallowed():
    def prime():
        raise RuntimeError("2 : InternalValidationError : res")

    where = location.read_location(_Raises(name="Shaft"), prime=prime)
    assert where["project_id"] is None


def test_nothing_readable_does_not_raise():
    where = location.read_location(_Raises())
    assert where["path"] == "?"
    assert where["folder_id"] is None
    assert location.incomplete(where) is True


def test_folder_cycle_terminates():
    loop = _Obj(name="A", id="f.a", isRoot=False)
    loop.parentFolder = loop
    where = location.read_location(_Obj(name="Shaft", parentFolder=loop))
    assert where["path_complete"] is False
    assert where["path"].endswith(" / Shaft")


def test_shown_never_prints_none():
    assert location.shown(None) == location.UNAVAILABLE
    assert location.shown("a.hub") == "a.hub"
    assert location.UNAVAILABLE.isascii()
