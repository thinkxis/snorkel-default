"""Verifies that the fixed unit files bring the stack up correctly, in
order, and deterministically across repeated cold boots."""
import json
import os
import shutil
import subprocess
import time

UNITS_DIR = "/app/units"
RUNTIME_DIR = "/run/miniinit"
N_BOOTS = 5
SERVICES = ["db.service", "cache-warmer.service", "api.service"]
DEPENDS_ON = {
    "cache-warmer.service": "db.service",
    "api.service": "cache-warmer.service",
}


def _boot_once():
    if os.path.exists(RUNTIME_DIR):
        shutil.rmtree(RUNTIME_DIR)
    subprocess.run(
        ["python3", "/app/miniinit.py", "boot", "--units-dir", UNITS_DIR,
         "--runtime-dir", RUNTIME_DIR],
        capture_output=True, text=True, timeout=30,
    )
    # give any background service process a moment to either settle or crash
    time.sleep(0.5)


def _ready_times():
    times = {}
    for name in SERVICES:
        path = os.path.join(RUNTIME_DIR, "ready", name)
        assert os.path.exists(path), f"{name} never became ready"
        times[name] = os.path.getmtime(path)
    return times


def _process_running(script_name):
    result = subprocess.run(
        ["pgrep", "-f", f"services/{script_name}"],
        capture_output=True, text=True,
    )
    return result.returncode == 0


def test_services_become_ready_in_strict_order_every_boot():
    """db must be ready before cache-warmer, which must be ready before api,
    on every cold boot -- not just on average."""
    for i in range(N_BOOTS):
        _boot_once()
        times = _ready_times()
        assert times["db.service"] < times["cache-warmer.service"], (
            f"boot #{i}: cache-warmer became ready before the database"
        )
        assert times["cache-warmer.service"] < times["api.service"], (
            f"boot #{i}: api became ready before the cache warmer"
        )


def test_dependent_services_stay_running_after_boot():
    """cache-warmer and api must still be alive after boot completes. If a
    service starts before its dependency is truly ready, it crashes
    immediately instead of settling into its long-running state."""
    for i in range(N_BOOTS):
        _boot_once()
        assert _process_running("db.sh"), f"boot #{i}: db is not running"
        assert _process_running("cache-warmer.sh"), (
            f"boot #{i}: cache-warmer is not running (likely crashed on a "
            f"database that wasn't actually ready yet)"
        )
        assert _process_running("api.sh"), (
            f"boot #{i}: api is not running (likely crashed on a cache "
            f"warmer that wasn't actually ready yet)"
        )


def test_no_unit_logs_active_before_its_dependency_is_ready():
    """Cross-check the event log directly: a unit's own 'active' event must
    never be logged before its dependency's ready marker was written."""
    for i in range(N_BOOTS):
        _boot_once()
        log_path = os.path.join(RUNTIME_DIR, "events.log")
        assert os.path.exists(log_path), f"boot #{i}: no events log produced"
        with open(log_path) as f:
            events = [json.loads(line) for line in f if line.strip()]

        active_times = {
            e["unit"]: e["time"] for e in events if e["event"] == "active"
        }
        for unit, dep in DEPENDS_ON.items():
            assert unit in active_times, (
                f"boot #{i}: {unit} never logged as active"
            )
            dep_ready_path = os.path.join(RUNTIME_DIR, "ready", dep)
            assert os.path.exists(dep_ready_path), (
                f"boot #{i}: {dep} has no ready marker to compare against"
            )
            dep_ready_time = os.path.getmtime(dep_ready_path)
            assert dep_ready_time <= active_times[unit], (
                f"boot #{i}: {unit} was marked active before its dependency "
                f"{dep} actually became ready"
            )
