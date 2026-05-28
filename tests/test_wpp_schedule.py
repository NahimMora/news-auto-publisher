from datetime import datetime

from meta import run_wpp_x


def test_wpp_allowed_window_defaults_to_9_until_midnight(monkeypatch):
    monkeypatch.setitem(run_wpp_x.CONFIG, "hora_inicio", 9)
    monkeypatch.setitem(run_wpp_x.CONFIG, "hora_fin", 0)

    assert run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 9, 0))
    assert run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 23, 59))
    assert not run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 0, 0))
    assert not run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 8, 59))


def test_wpp_allowed_window_supports_overnight_ranges(monkeypatch):
    monkeypatch.setitem(run_wpp_x.CONFIG, "hora_inicio", 22)
    monkeypatch.setitem(run_wpp_x.CONFIG, "hora_fin", 2)

    assert run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 22, 0))
    assert run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 1, 59))
    assert not run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 2, 0))
    assert not run_wpp_x._wpp_allowed_now(datetime(2026, 5, 28, 12, 0))
