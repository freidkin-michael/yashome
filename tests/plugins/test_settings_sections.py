"""Every plug-in settings section, with all plug-ins loaded: the save deep-copies each getter result and stores it as
JSON, so a section holding anything else (a Lock, a file, a generator) fails here, not as a stale save on the house."""
import json
import threading

import app as core


def _unstorable() -> dict:
    """section -> why the save could not store it, done the way _save_settings does it."""
    bad = {}
    for key, get in sorted(core.SETTINGS_SECTIONS.items()):
        try:
            json.dumps(core._section_copy(get), ensure_ascii=False)
        except Exception as e:                                   # noqa: BLE001 - every kind is a finding
            bad[key] = repr(e)
    return bad


def test_every_settings_section_deep_copies_and_stores_as_json():
    assert len(core.SETTINGS_SECTIONS) >= 5                      # the plug-ins are loaded, not an empty harness
    assert _unstorable() == {}


def test_a_section_holding_a_lock_is_found(monkeypatch):
    monkeypatch.setitem(core.SETTINGS_SECTIONS, "zz_lock", lambda: {"l": threading.Lock()})
    assert list(_unstorable()) == ["zz_lock"]
