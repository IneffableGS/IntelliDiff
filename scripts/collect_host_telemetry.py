#!/usr/bin/env python3
"""Standalone Zero-Dependency Host CPU / Memory / Swap Telemetry Sampler (IV-03).

Captures periodic host memory, swap, load average (Linux `/proc/meminfo`, `/proc/loadavg`)
and optional target process RSS/Swap (`/proc/<pid>/status`) for 4C8G intranet acceptance.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _read_linux_meminfo() -> dict[str, float]:
    out: dict[str, float] = {}
    p = Path("/proc/meminfo")
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if ":" not in line:
            continue
        k, rest = line.split(":", 1)
        parts = rest.strip().split()
        if parts and parts[0].isdigit():
            out[k.strip()] = round(float(parts[0]) / 1024.0, 2)  # MiB
    return out


def _read_linux_pid_mem(pid: int) -> dict[str, float]:
    out: dict[str, float] = {}
    p = Path(f"/proc/{pid}/status")
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        for key in ("VmRSS", "VmSwap", "VmHWM"):
            if line.startswith(f"{key}:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    out[key] = round(float(parts[1]) / 1024.0, 2)
    return out


def sample_once(pid: int | None = None) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "platform": platform.platform(),
        "cpuCount": os.cpu_count() or 0,
    }
    if os.name == "posix":
        mi = _read_linux_meminfo()
        rec["memTotalMb"] = mi.get("MemTotal", 0.0)
        rec["memAvailableMb"] = mi.get("MemAvailable", 0.0)
        rec["swapTotalMb"] = mi.get("SwapTotal", 0.0)
        rec["swapUsedMb"] = round(max(0.0, mi.get("SwapTotal", 0.0) - mi.get("SwapFree", 0.0)), 2)
        try:
            l1, l5, l15 = os.getloadavg()
            rec["loadAvg"] = [round(l1, 2), round(l5, 2), round(l15, 2)]
        except OSError:
            pass
        if pid:
            rec["targetPid"] = pid
            rec["targetProcessMb"] = _read_linux_pid_mem(pid)
    else:
        rec["note"] = "Windows host; full /proc/meminfo & /proc/<pid>/status telemetry activates on target Linux host."
    return rec


def main() -> int:
    parser = argparse.ArgumentParser(description="Sample host CPU / Memory / Swap telemetry for IV-03")
    parser.add_argument("--duration", type=float, default=5.0, help="Sampling duration seconds")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval seconds")
    parser.add_argument("--pid", type=int, default=0, help="Optional target process PID")
    parser.add_argument("--out", default="", help="Optional JSON output path")
    args = parser.parse_args()

    samples: list[dict[str, Any]] = []
    end_t = time.monotonic() + max(0.0, float(args.duration))
    while True:
        samples.append(sample_once(args.pid if args.pid > 0 else None))
        if time.monotonic() >= end_t:
            break
        time.sleep(max(0.1, float(args.interval)))

    peak_swap = max((float(s.get("swapUsedMb") or 0.0) for s in samples), default=0.0)
    min_avail = min((float(s.get("memAvailableMb") or 0.0) for s in samples), default=0.0)
    summary = {
        "sampleCount": len(samples),
        "peakSwapUsedMb": peak_swap,
        "minMemAvailableMb": min_avail,
        "samples": samples,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
