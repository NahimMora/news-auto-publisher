import time

from utils.file_manager import load_json, save_json


def _default_state():
    return {
        "version": 1,
        "supervisor": {
            "status": "idle",
            "last_clean_shutdown_at": None,
            "last_heartbeat": None,
        },
    }


def load_runtime_state(path):
    state = load_json(path, default=_default_state())
    if not isinstance(state, dict):
        return _default_state()

    supervisor = state.get("supervisor")
    if not isinstance(supervisor, dict):
        supervisor = {}

    normalized = dict(state)
    normalized["supervisor"] = supervisor
    normalized.setdefault("version", 1)
    return normalized


def register_start(path, interval_seconds, stale_after_seconds=900):
    now = int(time.time())
    state = load_runtime_state(path)
    supervisor = dict(state["supervisor"])

    previous_status = supervisor.get("status")
    previous_heartbeat = int(supervisor.get("last_heartbeat") or 0)
    running_recently = (
        previous_status == "running"
        and previous_heartbeat
        and (now - previous_heartbeat) <= int(stale_after_seconds)
    )
    recovering = previous_status == "running" and not running_recently

    if running_recently:
        return {
            "already_running": True,
            "recovering": False,
            "previous_status": previous_status,
            "previous_heartbeat": previous_heartbeat or None,
        }

    supervisor.update(
        {
            "status": "running",
            "interval_seconds": int(interval_seconds),
            "started_at": now,
            "last_heartbeat": now,
            "last_start_mode": "recovery" if recovering else "fresh",
            "current_cycle": None,
            "current_script": None,
        }
    )
    state["supervisor"] = supervisor
    save_json(path, state)
    return {
        "already_running": running_recently,
        "recovering": recovering,
        "previous_status": previous_status,
        "previous_heartbeat": previous_heartbeat or None,
    }


def heartbeat(path, current_script=None):
    state = load_runtime_state(path)
    supervisor = dict(state["supervisor"])
    supervisor["last_heartbeat"] = int(time.time())
    if current_script is not None:
        supervisor["current_script"] = current_script
    state["supervisor"] = supervisor
    save_json(path, state)
    return state


def mark_cycle_start(path, cycle_id):
    now = int(time.time())
    state = load_runtime_state(path)
    supervisor = dict(state["supervisor"])
    supervisor["status"] = "running"
    supervisor["last_heartbeat"] = now
    supervisor["current_cycle"] = {
        "cycle_id": cycle_id,
        "started_at": now,
        "status": "running",
    }
    state["supervisor"] = supervisor
    save_json(path, state)
    return state


def mark_cycle_end(path, cycle_id, success_count, total_count, results):
    now = int(time.time())
    state = load_runtime_state(path)
    supervisor = dict(state["supervisor"])
    supervisor["last_heartbeat"] = now
    supervisor["current_script"] = None
    supervisor["last_cycle"] = {
        "cycle_id": cycle_id,
        "finished_at": now,
        "success_count": int(success_count),
        "total_count": int(total_count),
        "results": list(results or []),
        "status": "ok" if int(success_count) == int(total_count) else "partial",
    }
    supervisor["current_cycle"] = None
    state["supervisor"] = supervisor
    save_json(path, state)
    return state


def mark_clean_stop(path):
    now = int(time.time())
    state = load_runtime_state(path)
    supervisor = dict(state["supervisor"])
    supervisor.update(
        {
            "status": "stopped",
            "current_cycle": None,
            "current_script": None,
            "last_heartbeat": now,
            "last_clean_shutdown_at": now,
        }
    )
    state["supervisor"] = supervisor
    save_json(path, state)
    return state
