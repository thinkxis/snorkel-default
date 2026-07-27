#!/usr/bin/env python3
"""
miniinit.py - a minimal systemd-like unit orchestrator.

Real systemd needs elevated container privileges (SYS_ADMIN / cgroup access)
that this sandbox does not grant. miniinit emulates the subset of systemd
unit-file semantics needed for this task, using plain subprocesses instead
of cgroups:

  [Unit]
  After=other.service
  Requires=other.service

  [Service]
  ExecStartPre=/path/to/check-or-setup
  ExecStart=/path/to/main-process
  Type=simple            # or notify

Behavior:
  - Units are started in an order consistent with After=/Requires=.
  - Requires= means: if the required unit's process is not currently
    running (or has failed), this unit is not started.
  - Before ExecStart runs, every ExecStartPre command is executed in
    order. If any ExecStartPre exits non-zero, miniinit retries it
    (with a short backoff) until a global per-unit timeout elapses,
    then marks the unit "failed". ExecStartPre does NOT enforce that a
    dependency is actually *ready* -- After=/Requires= only guarantee
    the dependency's process has been *launched*, not that it has
    finished initializing. Units that need to wait for a dependency to
    truly be ready must express that as their own ExecStartPre check.
  - For Type=notify units, the unit is only considered "active" once it
    writes a ready marker to $MINIINIT_RUNTIME_DIR/ready/<unit-name>.
    For Type=simple units, "active" is set as soon as the process has
    been spawned.

Usage:
  python3 miniinit.py boot --units-dir /app/units --runtime-dir /run/miniinit
  python3 miniinit.py status --runtime-dir /run/miniinit
"""
import argparse
import configparser
import json
import os
import shlex
import subprocess
import sys
import time

DEFAULT_UNITS_DIR = "/app/units"
DEFAULT_RUNTIME_DIR = "/run/miniinit"


def load_units(units_dir):
    units = {}
    for fname in sorted(os.listdir(units_dir)):
        if not fname.endswith(".service"):
            continue
        parser = configparser.ConfigParser(strict=False, delimiters=("=",))
        parser.optionxform = str
        parser.read(os.path.join(units_dir, fname))

        def get_list(section, key):
            if not parser.has_section(section) or not parser.has_option(section, key):
                return []
            raw = parser.get(section, key).strip()
            return [x for x in raw.split() if x]

        def get_all(section, key):
            # ExecStartPre may appear multiple times; configparser collapses
            # duplicate keys, so we also support newline-separated values.
            if not parser.has_section(section) or not parser.has_option(section, key):
                return []
            raw = parser.get(section, key)
            return [line.strip() for line in raw.splitlines() if line.strip()]

        units[fname] = {
            "after": get_list("Unit", "After"),
            "requires": get_list("Unit", "Requires"),
            "exec_start_pre": get_all("Service", "ExecStartPre"),
            "exec_start": parser.get("Service", "ExecStart", fallback="").strip(),
            "type": parser.get("Service", "Type", fallback="simple").strip(),
        }
    return units


def topo_order(units):
    order = []
    visited = set()
    visiting = set()

    def visit(name):
        if name in visited:
            return
        if name in visiting:
            raise RuntimeError(f"dependency cycle detected at {name}")
        visiting.add(name)
        deps = set(units[name]["after"]) | set(units[name]["requires"])
        for dep in sorted(deps):
            if dep in units:
                visit(dep)
        visiting.discard(name)
        visited.add(name)
        order.append(name)

    for name in sorted(units):
        visit(name)
    return order


def ready_marker_path(runtime_dir, name):
    return os.path.join(runtime_dir, "ready", name)


def log_event(runtime_dir, event):
    log_path = os.path.join(runtime_dir, "events.log")
    with open(log_path, "a") as f:
        f.write(json.dumps({"time": time.time(), **event}) + "\n")


def boot(units_dir, runtime_dir, exec_pre_timeout_sec=10.0, exec_pre_retry_sec=0.2):
    os.makedirs(os.path.join(runtime_dir, "ready"), exist_ok=True)
    os.makedirs(os.path.join(runtime_dir, "state"), exist_ok=True)
    # fresh boot: clear stale state
    for sub in ("ready", "state"):
        d = os.path.join(runtime_dir, sub)
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
    open(os.path.join(runtime_dir, "events.log"), "w").close()

    env = dict(os.environ)
    env["MINIINIT_RUNTIME_DIR"] = runtime_dir

    units = load_units(units_dir)
    order = topo_order(units)

    procs = {}
    failed = set()

    for name in order:
        unit = units[name]
        deps = set(unit["after"]) | set(unit["requires"])
        if any(d in failed for d in deps):
            failed.add(name)
            log_event(runtime_dir, {"unit": name, "event": "skipped_failed_dependency"})
            with open(os.path.join(runtime_dir, "state", name), "w") as f:
                f.write("failed")
            continue

        ok = True
        deadline = time.monotonic() + exec_pre_timeout_sec
        for cmd in unit["exec_start_pre"]:
            while True:
                result = subprocess.run(shlex.split(cmd), env=env)
                if result.returncode == 0:
                    break
                if time.monotonic() > deadline:
                    ok = False
                    break
                time.sleep(exec_pre_retry_sec)
            if not ok:
                break

        if not ok:
            failed.add(name)
            log_event(runtime_dir, {"unit": name, "event": "exec_start_pre_failed"})
            with open(os.path.join(runtime_dir, "state", name), "w") as f:
                f.write("failed")
            continue

        if unit["exec_start"]:
            proc = subprocess.Popen(
                shlex.split(unit["exec_start"]),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            procs[name] = proc

        if unit["type"] == "notify":
            marker = ready_marker_path(runtime_dir, name)
            deadline = time.monotonic() + exec_pre_timeout_sec
            while not os.path.exists(marker):
                if time.monotonic() > deadline:
                    failed.add(name)
                    break
                time.sleep(0.05)
            if name in failed:
                log_event(runtime_dir, {"unit": name, "event": "notify_timeout"})
                with open(os.path.join(runtime_dir, "state", name), "w") as f:
                    f.write("failed")
                continue

        log_event(runtime_dir, {"unit": name, "event": "active"})
        with open(os.path.join(runtime_dir, "state", name), "w") as f:
            f.write("active")

    # give background services a moment, then report
    print(json.dumps({"order": order, "failed": sorted(failed)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_boot = sub.add_parser("boot")
    p_boot.add_argument("--units-dir", default=DEFAULT_UNITS_DIR)
    p_boot.add_argument("--runtime-dir", default=DEFAULT_RUNTIME_DIR)

    args = parser.parse_args()
    if args.cmd == "boot":
        boot(args.units_dir, args.runtime_dir)
