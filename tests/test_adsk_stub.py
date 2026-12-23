"""The ``adsk`` stand-in of ``conftest.py`` is the same after a test patched it."""

import importlib

import pytest


def test_a_patched_attribute_is_put_back():
    core = importlib.import_module("adsk.core")
    before = core.Application.get
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(core.Application, "get", lambda: None)
        assert core.Application.get() is None
    assert core.Application.get is before


def test_an_attribute_no_test_has_read_survives_a_patch():
    core = importlib.import_module("adsk.core")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(core.NeverReadBefore, "cast", lambda p: p)
    assert core.NeverReadBefore.cast("x") is not None
