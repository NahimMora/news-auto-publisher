import time

from utils.file_manager import save_json
from utils.runtime_supervisor import (
    load_runtime_state,
    mark_clean_stop,
    mark_cycle_end,
    mark_cycle_start,
    register_start,
)


def test_register_start_detects_recovery_for_stale_running_state(tmp_path):
    state_path = tmp_path / "runtime_24x7_state.json"
    save_json(
        str(state_path),
        {
            "version": 1,
            "supervisor": {
                "status": "running",
                "last_heartbeat": int(time.time()) - 3600,
            },
        },
    )

    startup = register_start(str(state_path), 3600, stale_after_seconds=60)

    assert startup["recovering"] is True
    assert startup["already_running"] is False


def test_register_start_rejects_recent_running_instance(tmp_path):
    state_path = tmp_path / "runtime_24x7_state.json"
    save_json(
        str(state_path),
        {
            "version": 1,
            "supervisor": {
                "status": "running",
                "last_heartbeat": int(time.time()),
            },
        },
    )

    startup = register_start(str(state_path), 3600, stale_after_seconds=60)

    assert startup["already_running"] is True
    assert startup["recovering"] is False


def test_cycle_and_clean_stop_are_persisted(tmp_path):
    state_path = tmp_path / "runtime_24x7_state.json"

    startup = register_start(str(state_path), 3600, stale_after_seconds=60)
    assert startup["already_running"] is False

    mark_cycle_start(str(state_path), "cycle-1")
    mark_cycle_end(
        str(state_path),
        "cycle-1",
        success_count=2,
        total_count=3,
        results=[{"script": "scrape", "ok": True}],
    )
    mark_clean_stop(str(state_path))

    state = load_runtime_state(str(state_path))
    assert state["supervisor"]["status"] == "stopped"
    assert state["supervisor"]["last_cycle"]["cycle_id"] == "cycle-1"
    assert state["supervisor"]["last_cycle"]["status"] == "partial"
