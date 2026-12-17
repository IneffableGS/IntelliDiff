"""Unified execution governance, host/cgroup resource detection, global resource budget,
runtime environment/thread propagation, granular timeout & progress-stall tracking,
and sanitized process telemetry shared across manual and batch PDF comparison pipelines.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
try:
    import resource
except ImportError:  # Windows native runtime
    resource = None  # type: ignore[assignment]
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. Host & Container (cgroup v1 / v2) Resource Detection
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class HostResourceSnapshot:
    host_cpus: int
    effective_cpus: float
    effective_cpu_slots: int
    host_memory_gib: float
    effective_memory_gib: float
    available_memory_gib: float
    swap_total_gib: float
    swap_free_gib: float
    cgroup_version: str
    cpu_limited_by_cgroup: bool
    memory_limited_by_cgroup: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "hostCpus": self.host_cpus,
            "effectiveCpus": round(self.effective_cpus, 2),
            "effectiveCpuSlots": self.effective_cpu_slots,
            "hostMemoryGib": round(self.host_memory_gib, 2),
            "effectiveMemoryGib": round(self.effective_memory_gib, 2),
            "availableMemoryGib": round(self.available_memory_gib, 2),
            "swapTotalGib": round(self.swap_total_gib, 2),
            "swapFreeGib": round(self.swap_free_gib, 2),
            "cgroupVersion": self.cgroup_version,
            "cpuLimitedByCgroup": self.cpu_limited_by_cgroup,
            "memoryLimitedByCgroup": self.memory_limited_by_cgroup,
        }


def _read_text_safe(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _read_host_memory_info_gib() -> tuple[float, float, float, float]:
    """Return (total_gib, available_gib, swap_total_gib, swap_free_gib)."""
    if sys.platform == "win32":
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                gb = float(1024 ** 3)
                total = float(stat.ullTotalPhys) / gb
                avail = float(stat.ullAvailPhys) / gb
                swap_t = max(0.0, float(stat.ullTotalPageFile - stat.ullTotalPhys) / gb)
                swap_f = max(0.0, float(stat.ullAvailPageFile - stat.ullAvailPhys) / gb)
                return total, avail, swap_t, swap_f
        except Exception:
            return 0.0, 0.0, 0.0, 0.0

    meminfo = _read_text_safe("/proc/meminfo")
    if meminfo:
        vals: dict[str, int] = {}
        for line in meminfo.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                vals[parts[0].rstrip(":")] = int(parts[1])
        kb_to_gib = float(1024 * 1024)
        total = vals.get("MemTotal", 0) / kb_to_gib
        avail = vals.get("MemAvailable", vals.get("MemFree", 0)) / kb_to_gib
        swap_t = vals.get("SwapTotal", 0) / kb_to_gib
        swap_f = vals.get("SwapFree", 0) / kb_to_gib
        return total, avail, swap_t, swap_f

    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_size > 0:
            total = (pages * page_size) / float(1024 ** 3)
            return total, total, 0.0, 0.0
    except (AttributeError, ValueError, OSError):
        pass
    return 0.0, 0.0, 0.0, 0.0


def _detect_cgroup_limits(
    *,
    cgroup_root: Path = Path("/sys/fs/cgroup"),
) -> tuple[str, float | None, float | None, float | None]:
    """Detect cgroup v2 or v1 CPU quota (cores), memory limit (GiB), and memory usage (GiB)."""
    if sys.platform != "linux":
        return "none", None, None, None

    # --- cgroup v2 unified hierarchy ---
    v2_cpu_max = _read_text_safe(cgroup_root / "cpu.max")
    v2_mem_max = _read_text_safe(cgroup_root / "memory.max")
    if v2_cpu_max or v2_mem_max:
        cpu_quota_cores: float | None = None
        if v2_cpu_max:
            parts = v2_cpu_max.split()
            if len(parts) >= 2 and parts[0] != "max":
                try:
                    quota = int(parts[0])
                    period = int(parts[1])
                    if quota > 0 and period > 0:
                        cpu_quota_cores = quota / float(period)
                except ValueError:
                    pass
        mem_limit_gib: float | None = None
        mem_used_gib: float | None = None
        if v2_mem_max and v2_mem_max != "max":
            try:
                raw_bytes = int(v2_mem_max)
                # Ignore sentinel unlimited values (> 1 PiB)
                if 0 < raw_bytes < (1 << 50):
                    mem_limit_gib = raw_bytes / float(1024 ** 3)
            except ValueError:
                pass
        v2_mem_cur = _read_text_safe(cgroup_root / "memory.current")
        if v2_mem_cur.isdigit():
            mem_used_gib = int(v2_mem_cur) / float(1024 ** 3)
        return "v2", cpu_quota_cores, mem_limit_gib, mem_used_gib

    # --- cgroup v1 legacy hierarchy ---
    v1_quota = _read_text_safe(cgroup_root / "cpu" / "cpu.cfs_quota_us")
    v1_period = _read_text_safe(cgroup_root / "cpu" / "cpu.cfs_period_us")
    v1_mem = _read_text_safe(cgroup_root / "memory" / "memory.limit_in_bytes")
    v1_mem_used = _read_text_safe(cgroup_root / "memory" / "memory.usage_in_bytes")
    if v1_quota or v1_mem:
        cpu_quota_cores = None
        try:
            q_val = int(v1_quota)
            p_val = int(v1_period) if v1_period else 100_000
            if q_val > 0 and p_val > 0:
                cpu_quota_cores = q_val / float(p_val)
        except ValueError:
            pass
        mem_limit_gib = None
        mem_used_gib = None
        try:
            m_val = int(v1_mem)
            if 0 < m_val < (1 << 50):
                mem_limit_gib = m_val / float(1024 ** 3)
        except ValueError:
            pass
        if v1_mem_used.isdigit():
            mem_used_gib = int(v1_mem_used) / float(1024 ** 3)
        return "v1", cpu_quota_cores, mem_limit_gib, mem_used_gib

    return "none", None, None, None


def detect_host_resources(*, cgroup_root: Path = Path("/sys/fs/cgroup")) -> HostResourceSnapshot:
    """Detect effective host + container CPU and RAM resources."""
    host_cpus = max(1, int(os.cpu_count() or 1))
    affinity_cpus = host_cpus
    if hasattr(os, "sched_getaffinity"):
        try:
            affinity_cpus = max(1, len(os.sched_getaffinity(0)))
        except OSError:
            affinity_cpus = host_cpus

    cg_ver, cg_cpus, cg_mem_gib, cg_mem_used_gib = _detect_cgroup_limits(cgroup_root=cgroup_root)

    # Support explicit test/benchmark override PERF_EMULATED_CPUS without breaking normal runtime
    emulated_raw = os.environ.get("PERF_EMULATED_CPUS", "").strip()
    emulated_cpus: float | None = None
    if emulated_raw:
        try:
            val = float(emulated_raw)
            if val > 0:
                emulated_cpus = val
        except ValueError:
            pass

    effective_cpus = float(min(host_cpus, affinity_cpus))
    cpu_limited = False
    if cg_cpus is not None and cg_cpus < effective_cpus - 0.01:
        effective_cpus = cg_cpus
        cpu_limited = True
    if emulated_cpus is not None:
        effective_cpus = min(effective_cpus, emulated_cpus)

    effective_cpu_slots = max(1, int(math.floor(effective_cpus + 1e-6)))

    host_mem_gib, avail_mem_gib, swap_total_gib, swap_free_gib = _read_host_memory_info_gib()
    effective_mem_gib = host_mem_gib
    mem_limited = False
    if cg_mem_gib is not None and (effective_mem_gib <= 0 or cg_mem_gib < effective_mem_gib - 0.05):
        effective_mem_gib = cg_mem_gib
        mem_limited = True
        if cg_mem_used_gib is not None:
            cg_avail = max(0.0, cg_mem_gib - cg_mem_used_gib)
            avail_mem_gib = min(avail_mem_gib, cg_avail) if avail_mem_gib > 0 else cg_avail

    return HostResourceSnapshot(
        host_cpus=host_cpus,
        effective_cpus=effective_cpus,
        effective_cpu_slots=effective_cpu_slots,
        host_memory_gib=host_mem_gib,
        effective_memory_gib=effective_mem_gib,
        available_memory_gib=avail_mem_gib,
        swap_total_gib=swap_total_gib,
        swap_free_gib=swap_free_gib,
        cgroup_version=cg_ver,
        cpu_limited_by_cgroup=cpu_limited,
        memory_limited_by_cgroup=mem_limited,
    )


# ---------------------------------------------------------------------------
# 2. Dynamic Concurrency & Thread Budget Resolution
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class WorkerThreadBudget:
    effective_concurrency: int
    per_worker_cpus: int
    ocr_cpu_threads: int
    pdf_extract_threads: int
    visual_worker_threads: int
    blas_omp_threads: int
    opencv_threads: int

    def to_dict(self) -> dict[str, int]:
        return {
            "effectiveConcurrency": self.effective_concurrency,
            "perWorkerCpus": self.per_worker_cpus,
            "ocrCpuThreads": self.ocr_cpu_threads,
            "pdfExtractThreads": self.pdf_extract_threads,
            "visualWorkerThreads": self.visual_worker_threads,
            "blasOmpThreads": self.blas_omp_threads,
            "opencvThreads": self.opencv_threads,
        }


def resolve_dynamic_concurrency(
    requested: int,
    *,
    resources: HostResourceSnapshot | None = None,
    max_cap: int = 4,
    estimated_pages: int = 0,
) -> tuple[int, str]:
    """Resolve safe concurrency from effective CPU/RAM, auto-degrading on constrained hosts.

    - `requested > 0`: respects explicit user config up to `max_cap`, but logs if host is tight.
    - `requested <= 0` (auto):
      * effective_cpus <= 4 OR (effective_memory_gib > 0 and effective_memory_gib <= 10.0)
        OR (available_memory_gib > 0 and available_memory_gib < 2.2) -> 1 slot
      * effective_cpus >= 8 AND effective_memory_gib >= 16.0 -> min(max_cap, max(2, effective_cpus // 4))
      * otherwise -> 2 slots (unless large document >= 80 pages pushes to 1 on <= 12 GiB)
    """
    res = resources or detect_host_resources()
    if requested > 0:
        capped = max(1, min(max_cap, int(requested)))
        if capped > 1 and (
            res.effective_cpu_slots <= 2
            or (0 < res.effective_memory_gib <= 4.5)
        ):
            # Hard memory/CPU OOM protection even on explicit config when container is tiny (<=2 vCPU or <=4.5GiB)
            return 1, "degraded_constrained_container"
        return capped, "explicit_config"

    cpus = res.effective_cpu_slots
    mem = res.effective_memory_gib
    avail = res.available_memory_gib
    if cpus <= 4:
        return 1, "auto_cpu_lte_4"
    if 0 < mem <= 10.0:
        return 1, "auto_mem_lte_10gib"
    if 0 < avail < 2.2:
        return 1, "auto_low_available_mem"
    if estimated_pages >= 80 and (cpus < 8 or (0 < mem < 14.0)):
        return 1, "auto_large_doc_single_slot"
    if cpus >= 8 and (mem == 0.0 or mem >= 16.0):
        return max(1, min(max_cap, cpus // 4)), "auto_high_capacity"
    return max(1, min(max_cap, 2)), "auto_medium_capacity"


def compute_worker_thread_budget(
    effective_concurrency: int,
    *,
    resources: HostResourceSnapshot | None = None,
    explicit_ocr_threads: int | None = None,
) -> WorkerThreadBudget:
    """Coordinate per-worker thread pools so nested libraries never oversubscribe the host."""
    res = resources or detect_host_resources()
    conc = max(1, int(effective_concurrency))
    cpus = max(1, res.effective_cpu_slots)
    per_worker = max(1, cpus // conc)

    # Never choke OCR to 1 thread when per_worker >= 2; never oversubscribe when per_worker == 1.
    if explicit_ocr_threads is not None and explicit_ocr_threads >= 1:
        ocr_threads = min(max(1, per_worker), max(1, min(8, int(explicit_ocr_threads))))
        if per_worker >= 2 and ocr_threads < 2 and explicit_ocr_threads >= 2:
            ocr_threads = 2
    else:
        ocr_threads = min(6, per_worker) if per_worker >= 2 else 1

    # Extract runs 2 sides concurrently (old + new); keep <= 2 when per_worker >= 2 else 1
    extract_threads = 2 if per_worker >= 2 else 1
    visual_threads = max(1, min(4, per_worker))
    # Cap BLAS/OpenMP/OpenCV implicit pools to avoid nested oversubscription during parallel workers
    blas_omp = 1 if conc > 1 else min(2, per_worker)
    opencv_threads = 1 if conc > 1 else min(2, per_worker)

    return WorkerThreadBudget(
        effective_concurrency=conc,
        per_worker_cpus=per_worker,
        ocr_cpu_threads=ocr_threads,
        pdf_extract_threads=extract_threads,
        visual_worker_threads=visual_threads,
        blas_omp_threads=blas_omp,
        opencv_threads=opencv_threads,
    )


# ---------------------------------------------------------------------------
# 3. Unified Parent -> Child Runtime Env Propagation
# ---------------------------------------------------------------------------
def build_worker_runtime_env(
    settings: Any,
    *,
    effective_concurrency: int,
    resources: HostResourceSnapshot | None = None,
    compare_mode_override: str | None = None,
) -> dict[str, str]:
    """Build deterministic, sanitized child-worker environment variables from Settings + budget."""
    res = resources or detect_host_resources()
    raw_ocr_thr = os.environ.get("PADDLE_OCR_CPU_THREADS", "").strip()
    explicit_ocr_thr = int(raw_ocr_thr) if raw_ocr_thr.isdigit() and int(raw_ocr_thr) >= 1 else None
    budget = compute_worker_thread_budget(
        effective_concurrency,
        resources=res,
        explicit_ocr_threads=explicit_ocr_thr,
    )

    ocr_pref = str(
        getattr(settings, "ocr_engine_preference", None)
        or os.environ.get("OCR_ENGINE_PREFERENCE", "rapidocr")
        or "rapidocr"
    ).strip().lower()
    if ocr_pref not in {"rapidocr", "paddleocr", "onnx", "onnxruntime", "paddle"}:
        ocr_pref = "rapidocr"

    det_max_side = int(
        getattr(settings, "ocr_det_max_side_len", 0)
        or os.environ.get("OCR_DET_MAX_SIDE_LEN", "2000")
        or 2000
    )
    det_max_side = max(960, min(2400, det_max_side))

    compare_mode = str(
        compare_mode_override
        or getattr(settings, "pdf_compare_mode", None)
        or os.environ.get("PDF_COMPARE_MODE", "FULL_COMPARE")
        or "FULL_COMPARE"
    ).strip().upper()
    if compare_mode not in {"FULL_COMPARE", "ADAPTIVE_COMPARE", "CORE_FIELDS_COMPARE"}:
        compare_mode = "FULL_COMPARE"

    env_map: dict[str, str] = {
        "OCR_ENGINE_PREFERENCE": ocr_pref,
        "OCR_DET_MAX_SIDE_LEN": str(det_max_side),
        "PDF_COMPARE_MODE": compare_mode,
        "PADDLE_OCR_CPU_THREADS": str(budget.ocr_cpu_threads),
        "PDF_COMPARE_WORKER_THREADS": str(budget.visual_worker_threads),
        "PDF_COMPARE_EXTRACT_THREADS": str(budget.pdf_extract_threads),
        "OMP_NUM_THREADS": str(budget.blas_omp_threads),
        "OPENBLAS_NUM_THREADS": str(budget.blas_omp_threads),
        "MKL_NUM_THREADS": str(budget.blas_omp_threads),
        "VECLIB_MAXIMUM_THREADS": str(budget.blas_omp_threads),
        "NUMEXPR_NUM_THREADS": str(budget.blas_omp_threads),
        "OPENCV_FOR_THREADS_NUM": str(budget.opencv_threads),
        "FLAGS_use_mkldnn": "0",
        "FLAGS_enable_pir_api": "0",
        "FLAGS_enable_new_ir_in_executor": "0",
        "FLAGS_enable_ir_optim": "0",
        "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
    }

    # Propagate all PDF_COMPARE_* feature flags explicitly so child never drifts from parent Settings/env
    for env_key in (
        "PDF_COMPARE_V3_ENABLED",
        "PDF_COMPARE_SHADOW_MODE",
        "PDF_COMPARE_NATIVE_ROI_FAST",
        "PDF_COMPARE_DIFF_CARDS",
        "PDF_COMPARE_LLM_ASSIST",
        "PDF_COMPARE_SKIP_UNCHANGED_HYBRID_OCR",
        "PDF_COMPARE_VISUAL_DPI",
        "PDF_COMPARE_OCR_DPI",
    ):
        val = os.environ.get(env_key)
        if val is not None and val != "":
            env_map[env_key] = val

    return env_map


def apply_worker_runtime_env(env_map: dict[str, str]) -> dict[str, str]:
    """Force-apply resolved runtime env vars in a worker process and govern OpenCV thread pool."""
    for key, val in env_map.items():
        if val is not None:
            os.environ[str(key)] = str(val)
    # Govern OpenCV internal thread pool immediately (env var alone is ignored if cv2 already imported)
    try:
        import cv2

        cv_threads = int(env_map.get("OPENCV_FOR_THREADS_NUM") or "1")
        if hasattr(cv2, "setNumThreads"):
            cv2.setNumThreads(max(1, cv_threads))
    except Exception:
        pass
    return dict(env_map)


# ---------------------------------------------------------------------------
# 4. Global Shared Resource Budget (Manual + Batch Admission Controller)
# ---------------------------------------------------------------------------
class QueueTimeoutError(TimeoutError):
    """Raised when a task exceeds its queue admission timeout waiting for a compute slot."""


class WorkerStartupTimeoutError(TimeoutError):
    """Raised when a subprocess worker fails to start or reach ready state in time."""


class ProgressStallTimeoutError(TimeoutError):
    """Raised when a running task makes no effective progress within progress_stall_timeout_seconds."""


class StageTimeoutError(TimeoutError):
    """Raised when a single pipeline stage exceeds its stage timeout budget."""


class ResourceGovernanceUnavailableError(RuntimeError):
    """Raised Fail-Closed when cross-process lease governance state is quarantined or unavailable."""


class UnsafeGovernanceConfigError(RuntimeError):
    """Raised Fail-Closed when RESOURCE_GOVERNOR_LEASE_FILE=memory is used in an unsafe multi-worker topology."""


@dataclass
class SlotLease:
    lease_id: str
    task_kind: str  # "manual" | "batch"
    is_large_doc: bool
    estimated_pages: int
    acquired_at: float
    queue_wait_ms: float
    budget_capacity: int
    released: bool = False
    pid: int = 0
    pid_start_time: str = ""
    last_heartbeat_mono: float = 0.0
    governance_scope: str = "in_process"
    phase: str = "compute"  # "fetch" | "compute"
    parent_lease_id: str = ""
    resource_wait_ms: float = 0.0
    total_bytes: int = 0


def _get_pid_start_time(pid: int) -> str:
    """Return an OS process start-time token (Linux `/proc/<pid>/stat` field 22) to guard against PID reuse."""
    if pid <= 0 or sys.platform == "win32":
        return ""
    stat_path = Path(f"/proc/{int(pid)}/stat")
    try:
        if not stat_path.is_file():
            return ""
        raw = stat_path.read_text(encoding="utf-8", errors="ignore")
        rparen = raw.rfind(")")
        if rparen < 0:
            return ""
        # Fields after ') ' start at field 3 (state); field 22 (starttime) is index 19.
        fields = raw[rparen + 2 :].split()
        if len(fields) > 19:
            return fields[19]
    except Exception:
        return ""
    return ""


def _is_pid_alive(pid: int, *, expected_start_time: str = "") -> bool:
    """Return True if an OS process with `pid` (and matching start-time token when available) is alive."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        if expected_start_time:
            cur_st = _get_pid_start_time(pid)
            if cur_st and cur_st != expected_start_time:
                return False
        return True
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return int(exit_code.value) == 259  # STILL_ACTIVE
                return True
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    if expected_start_time:
        cur_st = _get_pid_start_time(pid)
        if cur_st and cur_st != expected_start_time:
            return False
    return True


def _parse_workers_from_argv(argv: list[str]) -> int:
    """Extract `--workers N` / `-w N` from an ASGI/WSGI command line."""
    workers = 1
    for idx, token in enumerate(argv):
        if token in {"--workers", "-w"} and idx + 1 < len(argv):
            try:
                workers = max(workers, int(argv[idx + 1]))
            except ValueError:
                pass
        elif token.startswith("--workers="):
            try:
                workers = max(workers, int(token.split("=", 1)[1]))
            except ValueError:
                pass
        elif token.startswith("-w") and len(token) > 2 and token[2:].isdigit():
            try:
                workers = max(workers, int(token[2:]))
            except ValueError:
                pass
    return workers


def _detect_parent_cmdline_workers() -> int:
    """Inspect current and parent process argv (Linux /proc/<ppid>/cmdline) for multi-worker flags."""
    workers = _parse_workers_from_argv(list(sys.argv))
    if sys.platform == "linux":
        try:
            ppid = os.getppid()
            if ppid > 1:
                raw = Path(f"/proc/{ppid}/cmdline").read_bytes()
                if raw:
                    parts = [p.decode("utf-8", errors="ignore") for p in raw.split(b"\x00") if p]
                    workers = max(workers, _parse_workers_from_argv(parts))
        except OSError:
            pass
    return workers


def _detect_multi_worker_env() -> int:
    """Detect configured multi-worker server count from WSGI/ASGI env vars and process cmdline."""
    max_workers = _detect_parent_cmdline_workers()
    for key in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_WORKERS"):
        raw = os.environ.get(key, "").strip()
        if not raw:
            continue
        try:
            val = int(raw)
            if val > max_workers:
                max_workers = val
        except ValueError:
            continue
    return max_workers


def _detect_configured_replicas() -> int:
    raw = os.environ.get("APP_REPLICAS", "").strip()
    if not raw:
        return 1
    try:
        return max(1, int(raw))
    except ValueError:
        return 1


def detect_deployment_topology(settings: Any = None) -> dict[str, Any]:
    """Summarize active worker/replica topology for resource governance safety validation."""
    web_workers = _detect_multi_worker_env()
    replicas = _detect_configured_replicas()
    cmdline_workers = _detect_parent_cmdline_workers()
    batch_subprocess = bool(getattr(settings, "batch_use_subprocess", True)) if settings is not None else False
    batch_conc = (
        int(
            getattr(settings, "batch_concurrency", 0)
            or getattr(settings, "batch_max_concurrency", 0)
            or 0
        )
        if settings is not None
        else 0
    )
    return {
        "configuredWebWorkers": web_workers,
        "configuredReplicas": replicas,
        "cmdlineWorkers": cmdline_workers,
        "multiWorkerDetected": web_workers > 1 or replicas > 1,
        "multiProcessBatchConfigured": bool(batch_subprocess and batch_conc > 1),
    }


def _default_governor_lease_file() -> Path | None:
    """Resolve cross-process lease registry path.

    - Explicit `RESOURCE_GOVERNOR_LEASE_FILE=memory` disables file locking (single-process / test only).
    - Explicit path enables cross-process file locking at that path (including in tests).
    - Default in production: `<repo>/.data/runtime/resource_leases.json`.
    - Default under pytest without explicit env var: in-process to keep unit tests isolated.
    """
    raw = os.environ.get("RESOURCE_GOVERNOR_LEASE_FILE", "").strip()
    if raw:
        if raw.lower() in {"memory", "none", "off", "disabled"}:
            return None
        return Path(raw)
    if "pytest" in sys.modules:
        return None
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / ".data" / "runtime" / "resource_leases.json"


def validate_governance_runtime_config(
    settings: Any = None,
    *,
    lease_file_path: str | Path | None = None,
    strict_multi_process_batch: bool = False,
) -> dict[str, Any]:
    """Fail-Closed startup/admission guardrail blocking unsafe `memory` lease configuration.

    Raises `UnsafeGovernanceConfigError` when `RESOURCE_GOVERNOR_LEASE_FILE=memory` (or no file lock)
    is active under multi-worker / multi-replica topologies, or when explicitly configured with
    multi-process batch workers that cannot share in-process memory.
    """
    raw_env = os.environ.get("RESOURCE_GOVERNOR_LEASE_FILE", "").strip()
    explicit_memory = raw_env.lower() in {"memory", "none", "off", "disabled"}
    resolved_path = Path(lease_file_path) if lease_file_path is not None else _default_governor_lease_file()
    topo = detect_deployment_topology(settings)
    if resolved_path is None:
        if topo["multiWorkerDetected"]:
            msg = (
                "Fail-Closed 阻断：RESOURCE_GOVERNOR_LEASE_FILE=memory 仅支持单进程模式，"
                f"当前检测到多 Worker/多副本配置（webWorkers={topo['configuredWebWorkers']}, "
                f"replicas={topo['configuredReplicas']}），请配置可写的本地共享租约文件路径。"
            )
            logger.error(msg)
            raise UnsafeGovernanceConfigError(msg)
        if explicit_memory and topo["multiProcessBatchConfigured"] and (
            strict_multi_process_batch or "pytest" not in sys.modules
        ):
            msg = (
                "Fail-Closed 阻断：RESOURCE_GOVERNOR_LEASE_FILE=memory 无法跨批量隔离工作子进程共享重计算准入状态"
                "（batch_use_subprocess=True 且并发 > 1），请配置共享租约文件路径或使用默认文件锁。"
            )
            logger.error(msg)
            raise UnsafeGovernanceConfigError(msg)
    return {
        "safe": True,
        "governanceScope": "cross_process_file_lock" if resolved_path is not None else "in_process",
        "leaseFile": str(resolved_path) if resolved_path is not None else "",
        **topo,
    }


def _compute_registry_checksum(core: dict[str, Any]) -> str:
    canonical = json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_and_verify_registry_file(path: Path) -> tuple[bool, dict[str, Any] | None, str]:
    """Parse and validate schema v1/v2/v3 registry JSON, verifying SHA-256 checksum for schema v3."""
    try:
        raw_text = path.read_text(encoding="utf-8")
        raw = json.loads(raw_text)
    except Exception as exc:  # noqa: BLE001
        return False, None, f"json_parse_error: {exc}"
    if not isinstance(raw, dict):
        return False, None, "non_object_root"

    schema = raw.get("schema")
    if schema == 3:
        if not isinstance(raw.get("leases"), dict) or not isinstance(raw.get("waiters"), list):
            return False, None, "schema_v3_invalid_structure"
        expected_checksum = str(raw.get("checksum") or "")
        core = {
            "schema": 3,
            "state": str(raw.get("state") or "healthy"),
            "quarantinedReason": str(raw.get("quarantinedReason") or ""),
            "quarantinedAt": float(raw.get("quarantinedAt") or 0.0),
            "leases": raw["leases"],
            "waiters": raw["waiters"],
        }
        actual_checksum = _compute_registry_checksum(core)
        if not expected_checksum or expected_checksum != actual_checksum:
            return False, None, "schema_v3_checksum_mismatch"
        return True, core, ""

    if schema == 2 and isinstance(raw.get("leases"), dict):
        leases = {str(k): v for k, v in raw["leases"].items() if isinstance(v, dict)}
        raw_w = raw.get("waiters")
        waiters = [w for w in raw_w if isinstance(w, dict) and w.get("waiterId")] if isinstance(raw_w, list) else []
        return (
            True,
            {
                "schema": 3,
                "state": "healthy",
                "quarantinedReason": "",
                "quarantinedAt": 0.0,
                "leases": leases,
                "waiters": waiters,
            },
            "",
        )

    # Backward-compatible read of legacy schema v1 flat dict
    if all(isinstance(v, dict) for v in raw.values()):
        leases = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        return (
            True,
            {
                "schema": 3,
                "state": "healthy",
                "quarantinedReason": "",
                "quarantinedAt": 0.0,
                "leases": leases,
                "waiters": [],
            },
            "",
        )
    return False, None, "unrecognized_registry_schema"


def _atomic_write_text_durable(target_path: Path, payload: str) -> None:
    """Atomically write + fsync a file via same-directory temp file + os.replace + parent dir fsync."""
    tmp_path = target_path.with_name(f"{target_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as tmp_fh:
            tmp_fh.write(payload)
            tmp_fh.flush()
            os.fsync(tmp_fh.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    if sys.platform != "win32":
        try:
            dir_fd = os.open(str(target_path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass


def _is_active_compute_large_doc(rec: dict[str, Any]) -> bool:
    return bool(rec.get("isLargeDoc")) and str(rec.get("phase") or "compute") == "compute"


class GlobalResourceGovernor:
    """Cross-process (file-lock) & in-process resource admission controller shared by manual and batch pipelines.

    Guarantees:
    1. Two-stage admission for unknown-page batch items: lightweight `phase="fetch"` allows
       parallel downloading while strict secondary `acquire_compute_permit()` enforces
       `activeLargeDocs <= maxLargeDocs` BEFORE entering heavy PDF comparison without deadlock.
    2. Fail-Closed lease registry durability: stable lock-file inode (`O_CREAT | O_RDWR`, never
       replaced/unlinked), SHA-256 checksummed schema v3 JSON, atomic `.bak` backup recovery, and
       Fail-Closed `quarantined` mode blocking new admissions when resource state is unrecoverable.
    3. Startup & admission guardrail blocking `RESOURCE_GOVERNOR_LEASE_FILE=memory` under unsafe
       multi-worker / multi-replica topologies.
    4. Crashed/OOM-killed or PID-reused process leases and crashed worker compute permits are
       automatically reaped via OS PID + start-time checks and heartbeat-aware TTL.
    5. Cross-process FIFO waiter queue enforces admission fairness across processes.
    """

    def __init__(
        self,
        *,
        lease_file_path: str | Path | None = None,
        lease_ttl_seconds: float = 3600.0,
        waiter_stale_seconds: float = 30.0,
    ) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._active_leases: dict[str, SlotLease] = {}
        self._waiters: deque[int] = deque()
        self._waiter_seq = 0
        self._seq = 0
        self._max_slots_override: int | None = None
        self._explicit_lease_file: Path | None = Path(lease_file_path) if lease_file_path is not None else None
        self._lease_ttl_seconds = max(1.0, float(lease_ttl_seconds))
        self._waiter_stale_seconds = max(5.0, float(waiter_stale_seconds))
        self._warned_multi_worker_memory = False

    def _resolve_lease_file(self) -> Path | None:
        if self._explicit_lease_file is not None:
            return self._explicit_lease_file
        return _default_governor_lease_file()

    def lease_file_path_str(self) -> str:
        resolved = self._resolve_lease_file()
        return str(resolved) if resolved is not None else ""

    def _is_multi_worker_memory_unsafe(self, lease_path: Path | None) -> tuple[bool, int]:
        topo = detect_deployment_topology()
        workers = int(topo["configuredWebWorkers"])
        unsafe = lease_path is None and bool(topo["multiWorkerDetected"])
        if unsafe and not self._warned_multi_worker_memory:
            self._warned_multi_worker_memory = True
            logger.warning(
                "RESOURCE_GOVERNOR_LEASE_FILE=memory is single-process only and UNSAFE when web workers=%d, "
                "replicas=%d; configure a shared writable file path on local storage for cross-process governance.",
                workers,
                int(topo["configuredReplicas"]),
            )
        return unsafe, workers

    def _assert_safe_topology(self) -> Path | None:
        lease_path = self._resolve_lease_file()
        unsafe, workers = self._is_multi_worker_memory_unsafe(lease_path)
        if unsafe:
            topo = detect_deployment_topology()
            raise UnsafeGovernanceConfigError(
                "Fail-Closed 阻断：RESOURCE_GOVERNOR_LEASE_FILE=memory 禁止在多 Worker/多副本部署下准入重计算任务"
                f"（webWorkers={workers}, replicas={topo['configuredReplicas']}）"
            )
        return lease_path

    def _local_leases_as_records(self) -> dict[str, dict[str, Any]]:
        now_wall = time.time()
        out: dict[str, dict[str, Any]] = {}
        for lid, lease in list(self._active_leases.items()):
            if lease.released:
                continue
            out[lid] = {
                "leaseId": lease.lease_id,
                "pid": lease.pid or os.getpid(),
                "pidStartTime": lease.pid_start_time or _get_pid_start_time(lease.pid or os.getpid()),
                "taskKind": lease.task_kind,
                "phase": lease.phase,
                "isLargeDoc": bool(lease.is_large_doc),
                "estimatedPages": int(lease.estimated_pages or 0),
                "totalBytes": int(lease.total_bytes or 0),
                "acquiredWallTs": now_wall,
                "heartbeatWallTs": now_wall,
            }
        return out

    def _with_file_registry(
        self,
        mutator: Any,
        *,
        fail_closed_on_io_error: bool = False,
    ) -> tuple[bool, Any]:
        """Run `mutator(state_dict) -> (modified, result)` under an OS-level cross-process file lock.

        Lock durability invariants:
        - Lock file (`<lease>.lock`) is opened via `O_CREAT | O_RDWR` and NEVER replaced or unlinked,
          guaranteeing all processes lock the exact same inode.
        - Data file (`<lease>`) and verified backup (`<lease>.bak`) carry schema v3 SHA-256 checksums
          and are updated via same-directory temp file + `fsync` + `os.replace`.
        - On unrecoverable primary + backup corruption, enters Fail-Closed `quarantined` state instead
          of silently resetting to an empty registry.
        """
        lease_path = self._resolve_lease_file()
        if lease_path is None:
            self._is_multi_worker_memory_unsafe(None)
            return False, None
        try:
            lease_path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = lease_path.with_suffix(lease_path.suffix + ".lock")
            backup_path = lease_path.with_suffix(lease_path.suffix + ".bak")
            lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
            with os.fdopen(lock_fd, "r+", encoding="utf-8") as lock_fh:
                if sys.platform == "win32":
                    import msvcrt

                    lock_fh.seek(0)
                    msvcrt.locking(lock_fh.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                try:
                    registry_state = "healthy"
                    quarantined_reason = ""
                    quarantined_at = 0.0
                    leases: dict[str, dict[str, Any]] = {}
                    waiters: list[dict[str, Any]] = []
                    pruned = False
                    if lease_path.is_file():
                        ok_primary, parsed_primary, err_primary = _parse_and_verify_registry_file(lease_path)
                        if ok_primary and parsed_primary is not None:
                            registry_state = str(parsed_primary.get("state") or "healthy")
                            quarantined_reason = str(parsed_primary.get("quarantinedReason") or "")
                            quarantined_at = float(parsed_primary.get("quarantinedAt") or 0.0)
                            leases = {
                                str(k): v for k, v in parsed_primary["leases"].items() if isinstance(v, dict)
                            }
                            waiters = [
                                w
                                for w in parsed_primary["waiters"]
                                if isinstance(w, dict) and w.get("waiterId")
                            ]
                        else:
                            # Attempt recovery from verified backup first
                            ok_bak = False
                            parsed_bak: dict[str, Any] | None = None
                            if backup_path.is_file():
                                ok_bak, parsed_bak, _ = _parse_and_verify_registry_file(backup_path)
                            if (
                                ok_bak
                                and parsed_bak is not None
                                and str(parsed_bak.get("state") or "healthy") == "healthy"
                            ):
                                logger.warning(
                                    "GlobalResourceGovernor lease file %s corrupted (%s); recovered active state from verified backup %s.",
                                    lease_path,
                                    err_primary,
                                    backup_path,
                                )
                                registry_state = "healthy"
                                leases = {
                                    str(k): v for k, v in parsed_bak["leases"].items() if isinstance(v, dict)
                                }
                                waiters = [
                                    w
                                    for w in parsed_bak["waiters"]
                                    if isinstance(w, dict) and w.get("waiterId")
                                ]
                                pruned = True
                            else:
                                # Fail-Closed quarantine: never reset to empty healthy registry!
                                archive_path = lease_path.with_name(
                                    f"{lease_path.name}.corrupt.{int(time.time() * 1000)}"
                                )
                                try:
                                    shutil.copy2(lease_path, archive_path)
                                except Exception:
                                    pass
                                registry_state = "quarantined"
                                quarantined_reason = f"unrecoverable_lease_corruption:{err_primary}"
                                quarantined_at = time.time()
                                leases = self._local_leases_as_records()
                                waiters = []
                                pruned = True
                                logger.error(
                                    "GlobalResourceGovernor entered FAIL-CLOSED quarantine for %s (%s); "
                                    "new admissions are blocked until explicit recovery (archived corrupt file to %s).",
                                    lease_path,
                                    err_primary,
                                    archive_path,
                                )

                    # Reap stale / dead-PID / PID-reused leases & crashed worker compute permits
                    now_wall = time.time()
                    for lid in list(leases.keys()):
                        rec = leases[lid]
                        rec_pid = int(rec.get("pid") or 0)
                        rec_start = str(rec.get("pidStartTime") or "")
                        hb_ts = float(rec.get("heartbeatWallTs") or 0.0)
                        acq_ts = float(rec.get("acquiredWallTs") or 0.0)
                        last_alive_ts = max(hb_ts, acq_ts)
                        expired = last_alive_ts > 0 and (now_wall - last_alive_ts) > self._lease_ttl_seconds
                        if expired or not _is_pid_alive(rec_pid, expected_start_time=rec_start):
                            leases.pop(lid, None)
                            pruned = True
                            continue
                        # If a batch worker subprocess holding a secondary compute permit crashed/OOM'd,
                        # immediately demote its compute permit back to fetch so large-doc capacity is never leaked.
                        worker_pid = int(rec.get("workerPid") or 0)
                        worker_start = str(rec.get("workerPidStartTime") or "")
                        if (
                            worker_pid > 0
                            and worker_pid != rec_pid
                            and str(rec.get("phase") or "compute") == "compute"
                            and not _is_pid_alive(worker_pid, expected_start_time=worker_start)
                        ):
                            rec["phase"] = "fetch"
                            rec["isLargeDoc"] = False
                            rec["workerPid"] = 0
                            rec["workerPidStartTime"] = ""
                            rec["heartbeatWallTs"] = now_wall
                            pruned = True

                    # Reap dead-PID / PID-reused / stale waiters
                    alive_waiters: list[dict[str, Any]] = []
                    for w in waiters:
                        w_pid = int(w.get("pid") or 0)
                        w_start = str(w.get("pidStartTime") or "")
                        w_hb = max(float(w.get("heartbeatWallTs") or 0.0), float(w.get("enqueuedWallTs") or 0.0))
                        w_stale = w_hb > 0 and (now_wall - w_hb) > self._waiter_stale_seconds
                        if not w_stale and _is_pid_alive(w_pid, expected_start_time=w_start):
                            alive_waiters.append(w)
                        else:
                            pruned = True
                    alive_waiters.sort(
                        key=lambda item: (float(item.get("enqueuedWallTs") or 0.0), str(item.get("waiterId") or ""))
                    )

                    state: dict[str, Any] = {
                        "schema": 3,
                        "state": registry_state,
                        "quarantinedReason": quarantined_reason,
                        "quarantinedAt": quarantined_at,
                        "leases": leases,
                        "waiters": alive_waiters,
                    }
                    modified, result = mutator(state)
                    if modified or pruned:
                        core = {
                            "schema": 3,
                            "state": str(state.get("state") or "healthy"),
                            "quarantinedReason": str(state.get("quarantinedReason") or ""),
                            "quarantinedAt": float(state.get("quarantinedAt") or 0.0),
                            "leases": state["leases"],
                            "waiters": state["waiters"],
                        }
                        envelope = {**core, "checksum": _compute_registry_checksum(core)}
                        payload = json.dumps(envelope, ensure_ascii=False)
                        _atomic_write_text_durable(lease_path, payload)
                        if core["state"] == "healthy":
                            _atomic_write_text_durable(backup_path, payload)
                    return True, result
                finally:
                    if sys.platform == "win32":
                        import msvcrt

                        try:
                            lock_fh.seek(0)
                            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                        except Exception:
                            pass
                    else:
                        import fcntl

                        try:
                            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                        except Exception:
                            pass
        except (ResourceGovernanceUnavailableError, UnsafeGovernanceConfigError):
            raise
        except Exception as exc:  # noqa: BLE001
            if fail_closed_on_io_error:
                msg = f"Fail-Closed 阻断：跨进程资源租约文件 {lease_path} 锁或读写不可用（{exc}）"
                logger.error(msg)
                raise ResourceGovernanceUnavailableError(msg) from exc
            logger.warning("cross-process lease registry I/O error on %s: %s", lease_path, exc)
            return False, None

    def recover_quarantined_registry(self, *, force: bool = False) -> dict[str, Any]:
        """Explicitly recover a Fail-Closed quarantined lease registry once active workers have drained."""
        lease_path = self._resolve_lease_file()
        if lease_path is None:
            return {"recovered": True, "wasQuarantined": False, "activeTotal": len(self._active_leases)}

        def _recover(state: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
            was_q = str(state.get("state") or "healthy") == "quarantined"
            active_n = len(state["leases"])
            if not was_q:
                return False, {"recovered": True, "wasQuarantined": False, "activeTotal": active_n}
            if active_n > 0 and not force:
                return False, {
                    "recovered": False,
                    "wasQuarantined": True,
                    "reason": "active_leases_present",
                    "activeTotal": active_n,
                }
            state["state"] = "healthy"
            state["quarantinedReason"] = ""
            state["quarantinedAt"] = 0.0
            state["waiters"] = []
            if force:
                state["leases"] = {}
            return True, {
                "recovered": True,
                "wasQuarantined": True,
                "activeTotal": len(state["leases"]),
                "forced": bool(force),
            }

        ok, res = self._with_file_registry(_recover, fail_closed_on_io_error=True)
        if not ok or not isinstance(res, dict):
            raise ResourceGovernanceUnavailableError("无法恢复跨进程资源租约注册表")
        return res

    def resolve_capacity(
        self,
        *,
        requested_max: int = 0,
        resources: HostResourceSnapshot | None = None,
    ) -> tuple[int, str, HostResourceSnapshot]:
        res = resources or detect_host_resources()
        if self._max_slots_override is not None:
            return max(1, self._max_slots_override), "override", res
        cap, reason = resolve_dynamic_concurrency(requested_max, resources=res, max_cap=4)
        return cap, reason, res

    def set_max_slots_override(self, max_slots: int | None) -> None:
        with self._cond:
            self._max_slots_override = max_slots
            self._cond.notify_all()

    def snapshot(self) -> dict[str, Any]:
        lease_path = self._resolve_lease_file()
        multi_unsafe, configured_workers = self._is_multi_worker_memory_unsafe(lease_path)
        ok, cross_stats = self._with_file_registry(
            lambda state: (
                False,
                {
                    "activeTotal": len(state["leases"]),
                    "activeManual": sum(1 for r in state["leases"].values() if r.get("taskKind") == "manual"),
                    "activeBatch": sum(1 for r in state["leases"].values() if r.get("taskKind") == "batch"),
                    "activeFetch": sum(
                        1 for r in state["leases"].values() if str(r.get("phase") or "compute") == "fetch"
                    ),
                    "activeCompute": sum(
                        1 for r in state["leases"].values() if str(r.get("phase") or "compute") == "compute"
                    ),
                    "activeLargeDocs": sum(
                        1 for r in state["leases"].values() if _is_active_compute_large_doc(r)
                    ),
                    "activePids": sorted(
                        {int(r.get("pid") or 0) for r in state["leases"].values() if int(r.get("pid") or 0) > 0}
                    ),
                    "waitingCrossProcess": len(state["waiters"]),
                    "registryHealth": str(state.get("state") or "healthy"),
                    "quarantined": str(state.get("state") or "healthy") == "quarantined",
                    "quarantinedReason": str(state.get("quarantinedReason") or ""),
                },
            )
        )
        if ok and isinstance(cross_stats, dict):
            return {
                **cross_stats,
                "governanceScope": "cross_process_file_lock",
                "leaseFile": str(lease_path) if lease_path else "",
                "multiWorkerUnsafe": False,
                "configuredWebWorkers": configured_workers,
            }
        with self._cond:
            leases = list(self._active_leases.values())
            waiting_local = len(self._waiters)
        return {
            "activeTotal": len(leases),
            "activeManual": sum(1 for x in leases if x.task_kind == "manual"),
            "activeBatch": sum(1 for x in leases if x.task_kind == "batch"),
            "activeFetch": sum(1 for x in leases if x.phase == "fetch"),
            "activeCompute": sum(1 for x in leases if x.phase == "compute"),
            "activeLargeDocs": sum(1 for x in leases if x.is_large_doc and x.phase == "compute"),
            "activePids": [os.getpid()] if leases else [],
            "waitingCrossProcess": waiting_local,
            "registryHealth": "unavailable" if lease_path is not None else "healthy",
            "quarantined": False,
            "quarantinedReason": "",
            "governanceScope": "in_process" if lease_path is None else "cross_process_file_lock_unavailable",
            "leaseFile": str(lease_path) if lease_path else "",
            "multiWorkerUnsafe": multi_unsafe,
            "configuredWebWorkers": configured_workers,
        }

    def acquire(
        self,
        *,
        task_kind: str,
        requested_max_slots: int = 0,
        estimated_pages: int = 0,
        large_doc_page_threshold: int = 60,
        queue_timeout_seconds: float = 120.0,
        cancel_event: threading.Event | None = None,
        phase: str = "compute",
    ) -> SlotLease:
        self._assert_safe_topology()
        started = time.monotonic()
        enqueued_wall = time.time()
        deadline = started + max(0.05, float(queue_timeout_seconds)) if queue_timeout_seconds > 0 else None
        norm_phase = "fetch" if str(phase or "compute").strip().lower() == "fetch" else "compute"
        is_large = (
            False
            if norm_phase == "fetch"
            else int(estimated_pages or 0) >= max(20, int(large_doc_page_threshold))
        )
        my_pid = os.getpid()
        my_start_time = _get_pid_start_time(my_pid)

        with self._cond:
            self._waiter_seq += 1
            ticket = self._waiter_seq
            self._waiters.append(ticket)
            waiter_id = f"w-{task_kind}-p{my_pid}-t{threading.get_ident()}-{ticket}"
            registered_in_file = False
            try:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("任务排队期间被取消")

                    cap, _reason, res = self.resolve_capacity(requested_max=requested_max_slots)
                    max_large = (
                        1
                        if (res.effective_cpu_slots <= 8 or (0 < res.effective_memory_gib <= 16.0))
                        else max(1, cap // 2)
                    )

                    is_local_head = (not self._waiters) or (self._waiters[0] == ticket)
                    use_file_registry = self._resolve_lease_file() is not None

                    if is_local_head or use_file_registry:
                        self._seq += 1
                        candidate_lid = f"{task_kind}-p{my_pid}-{self._seq}"

                        def _try_file_admit(
                            state: dict[str, Any],
                        ) -> tuple[bool, tuple[str, int, int, str]]:
                            if str(state.get("state") or "healthy") == "quarantined":
                                return False, (
                                    "quarantined",
                                    len(state["leases"]),
                                    sum(1 for r in state["leases"].values() if _is_active_compute_large_doc(r)),
                                    str(state.get("quarantinedReason") or "corrupted_registry"),
                                )
                            recs: dict[str, dict[str, Any]] = state["leases"]
                            waiters_list: list[dict[str, Any]] = state["waiters"]
                            now_wall = time.time()

                            found_w = None
                            for w in waiters_list:
                                if w.get("waiterId") == waiter_id:
                                    found_w = w
                                    break
                            modified_queue = False
                            if found_w is None:
                                found_w = {
                                    "waiterId": waiter_id,
                                    "waitKind": "slot",
                                    "pid": my_pid,
                                    "pidStartTime": my_start_time,
                                    "taskKind": task_kind,
                                    "phase": norm_phase,
                                    "isLargeDoc": is_large,
                                    "enqueuedWallTs": enqueued_wall,
                                    "heartbeatWallTs": now_wall,
                                }
                                waiters_list.append(found_w)
                                waiters_list.sort(
                                    key=lambda item: (
                                        float(item.get("enqueuedWallTs") or 0.0),
                                        str(item.get("waiterId") or ""),
                                    )
                                )
                                modified_queue = True
                            elif (now_wall - float(found_w.get("heartbeatWallTs") or 0.0)) >= 2.0:
                                found_w["heartbeatWallTs"] = now_wall
                                modified_queue = True

                            act_tot = len(recs)
                            act_lg = sum(1 for r in recs.values() if _is_active_compute_large_doc(r))
                            mem_blk = (
                                act_tot >= 1
                                and res.available_memory_gib > 0
                                and res.available_memory_gib < 1.2
                            )
                            self_eligible = (
                                (act_tot < cap) and (not is_large or act_lg < max_large) and not mem_blk
                            )

                            # Cross-process FIFO: yield if any earlier waiter (slot or compute_upgrade)
                            # is ALSO eligible right now.
                            earlier_eligible = False
                            if self_eligible:
                                for w in waiters_list:
                                    if w.get("waiterId") == waiter_id:
                                        break
                                    w_large = bool(w.get("isLargeDoc"))
                                    w_kind = str(w.get("waitKind") or "slot")
                                    if w_kind == "compute_upgrade":
                                        # Earlier compute_upgrade waiter only needs large-doc / memory budget
                                        if (not w_large or act_lg < max_large) and not mem_blk:
                                            earlier_eligible = True
                                            break
                                    elif (act_tot < cap) and (not w_large or act_lg < max_large) and not mem_blk:
                                        earlier_eligible = True
                                        break

                            admitted = self_eligible and not earlier_eligible
                            if admitted:
                                state["waiters"] = [w for w in waiters_list if w.get("waiterId") != waiter_id]
                                recs[candidate_lid] = {
                                    "leaseId": candidate_lid,
                                    "pid": my_pid,
                                    "pidStartTime": my_start_time,
                                    "taskKind": task_kind,
                                    "phase": norm_phase,
                                    "isLargeDoc": is_large,
                                    "estimatedPages": int(estimated_pages or 0),
                                    "totalBytes": 0,
                                    "workerPid": 0,
                                    "workerPidStartTime": "",
                                    "acquiredWallTs": now_wall,
                                    "heartbeatWallTs": now_wall,
                                }
                                return True, ("admitted", act_tot, act_lg, "")
                            return modified_queue, ("wait", act_tot, act_lg, "")

                        used_file, file_res = self._with_file_registry(
                            _try_file_admit,
                            fail_closed_on_io_error=use_file_registry,
                        )
                        if used_file and isinstance(file_res, tuple):
                            status, active_total, active_large, q_reason = file_res
                            if status == "quarantined":
                                raise ResourceGovernanceUnavailableError(
                                    f"Fail-Closed 阻断：资源租约注册表已隔离（{q_reason}），禁止准入新重计算任务直至显式恢复"
                                )
                            registered_in_file = True
                            admitted = status == "admitted"
                            scope = "cross_process_file_lock"
                        elif is_local_head:
                            active_total = len(self._active_leases)
                            active_large = sum(
                                1
                                for x in self._active_leases.values()
                                if x.is_large_doc and x.phase == "compute"
                            )
                            mem_pressure_block = (
                                active_total >= 1
                                and res.available_memory_gib > 0
                                and res.available_memory_gib < 1.2
                            )
                            admitted = (
                                active_total < cap
                                and (not is_large or active_large < max_large)
                                and not mem_pressure_block
                            )
                            scope = "in_process"
                        else:
                            admitted = False
                            active_total = len(self._active_leases)
                            active_large = sum(
                                1
                                for x in self._active_leases.values()
                                if x.is_large_doc and x.phase == "compute"
                            )
                            scope = "in_process"

                        if admitted:
                            registered_in_file = False
                            now = time.monotonic()
                            lease = SlotLease(
                                lease_id=candidate_lid,
                                task_kind=task_kind,
                                is_large_doc=is_large,
                                estimated_pages=int(estimated_pages or 0),
                                acquired_at=now,
                                queue_wait_ms=round((now - started) * 1000.0, 1),
                                budget_capacity=cap,
                                pid=my_pid,
                                pid_start_time=my_start_time,
                                last_heartbeat_mono=now,
                                governance_scope=scope,
                                phase=norm_phase,
                            )
                            self._active_leases[candidate_lid] = lease
                            self._cond.notify_all()
                            return lease
                    else:
                        active_total = len(self._active_leases)
                        active_large = sum(
                            1
                            for x in self._active_leases.values()
                            if x.is_large_doc and x.phase == "compute"
                        )

                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise QueueTimeoutError(
                                f"任务排队超时（等待 {round(time.monotonic() - started, 1)}s > 队列上限 {queue_timeout_seconds}s，"
                                f"当前活跃槽位 {active_total}/{cap}，大文档 {active_large}/{max_large}）"
                            )
                        wait_s = min(0.08 if use_file_registry else 0.5, remaining)
                    else:
                        wait_s = 0.08 if use_file_registry else 0.5
                    self._cond.wait(timeout=wait_s)
            finally:
                if registered_in_file:
                    def _remove_waiter(state: dict[str, Any]) -> tuple[bool, None]:
                        before = len(state["waiters"])
                        state["waiters"] = [w for w in state["waiters"] if w.get("waiterId") != waiter_id]
                        return len(state["waiters"]) != before, None

                    self._with_file_registry(_remove_waiter)
                try:
                    self._waiters.remove(ticket)
                except ValueError:
                    pass
                self._cond.notify_all()

    def acquire_compute_permit(
        self,
        *,
        parent_lease_id: str | None = None,
        parent_lease: SlotLease | None = None,
        task_kind: str = "batch",
        requested_max_slots: int = 0,
        estimated_pages: int = 0,
        total_bytes: int = 0,
        large_doc_page_threshold: int = 60,
        large_doc_size_mb_threshold: float = 20.0,
        queue_timeout_seconds: float = 300.0,
        cancel_event: threading.Event | None = None,
        on_wait_heartbeat: Callable[[float], None] | None = None,
    ) -> SlotLease:
        """Two-stage secondary heavy-compute admission gate called AFTER real page count & size are known.

        When `parent_lease_id` (or `parent_lease`) is provided, promotes the existing `"fetch"` lease
        in place (consuming 0 extra total slots, eliminating deadlock) while strictly enforcing
        `activeLargeDocs <= maxLargeDocs` and cross-process FIFO fairness before heavy PDF comparison.
        """
        self._assert_safe_topology()
        parent_lid = str(parent_lease_id or (parent_lease.lease_id if parent_lease is not None else "") or "").strip()
        pages_n = max(0, int(estimated_pages or 0))
        bytes_n = max(0, int(total_bytes or 0))
        size_is_large = (
            large_doc_size_mb_threshold > 0
            and bytes_n >= int(float(large_doc_size_mb_threshold) * 1024 * 1024)
        )
        is_large = pages_n >= max(20, int(large_doc_page_threshold)) or size_is_large

        if not parent_lid:
            effective_pages = max(pages_n, max(20, int(large_doc_page_threshold))) if is_large else pages_n
            return self.acquire(
                task_kind=task_kind,
                requested_max_slots=requested_max_slots,
                estimated_pages=effective_pages,
                large_doc_page_threshold=large_doc_page_threshold,
                queue_timeout_seconds=queue_timeout_seconds,
                cancel_event=cancel_event,
                phase="compute",
            )

        started = time.monotonic()
        enqueued_wall = time.time()
        deadline = started + max(0.05, float(queue_timeout_seconds)) if queue_timeout_seconds > 0 else None
        my_pid = os.getpid()
        my_start_time = _get_pid_start_time(my_pid)
        last_cb_mono = 0.0

        with self._cond:
            self._waiter_seq += 1
            ticket = self._waiter_seq
            waiter_id = f"w-compute-{task_kind}-p{my_pid}-t{threading.get_ident()}-{ticket}"
            registered_in_file = False
            try:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("重计算准入等待期间被取消")

                    cap, _reason, res = self.resolve_capacity(requested_max=requested_max_slots)
                    max_large = (
                        1
                        if (res.effective_cpu_slots <= 8 or (0 < res.effective_memory_gib <= 16.0))
                        else max(1, cap // 2)
                    )
                    use_file_registry = self._resolve_lease_file() is not None

                    def _try_file_promote(
                        state: dict[str, Any],
                    ) -> tuple[bool, tuple[str, int, int, str]]:
                        if str(state.get("state") or "healthy") == "quarantined":
                            return False, (
                                "quarantined",
                                len(state["leases"]),
                                sum(1 for r in state["leases"].values() if _is_active_compute_large_doc(r)),
                                str(state.get("quarantinedReason") or "corrupted_registry"),
                            )
                        recs: dict[str, dict[str, Any]] = state["leases"]
                        waiters_list: list[dict[str, Any]] = state["waiters"]
                        now_wall = time.time()

                        parent_rec = recs.get(parent_lid)
                        if not isinstance(parent_rec, dict):
                            return False, ("parent_missing", len(recs), 0, "")

                        # Keep parent fetch lease heartbeat fresh while waiting for compute permit
                        modified = False
                        if (now_wall - float(parent_rec.get("heartbeatWallTs") or 0.0)) >= 2.0:
                            parent_rec["heartbeatWallTs"] = now_wall
                            modified = True

                        found_w = None
                        for w in waiters_list:
                            if w.get("waiterId") == waiter_id:
                                found_w = w
                                break
                        if found_w is None:
                            found_w = {
                                "waiterId": waiter_id,
                                "waitKind": "compute_upgrade",
                                "parentLeaseId": parent_lid,
                                "pid": my_pid,
                                "pidStartTime": my_start_time,
                                "taskKind": task_kind,
                                "isLargeDoc": is_large,
                                "enqueuedWallTs": enqueued_wall,
                                "heartbeatWallTs": now_wall,
                            }
                            waiters_list.append(found_w)
                            waiters_list.sort(
                                key=lambda item: (
                                    float(item.get("enqueuedWallTs") or 0.0),
                                    str(item.get("waiterId") or ""),
                                )
                            )
                            modified = True
                        elif (now_wall - float(found_w.get("heartbeatWallTs") or 0.0)) >= 2.0:
                            found_w["heartbeatWallTs"] = now_wall
                            modified = True

                        act_compute_excl_self = sum(
                            1
                            for lid, r in recs.items()
                            if lid != parent_lid and str(r.get("phase") or "compute") == "compute"
                        )
                        act_lg_excl_self = sum(
                            1
                            for lid, r in recs.items()
                            if lid != parent_lid and _is_active_compute_large_doc(r)
                        )
                        mem_blk = (
                            act_compute_excl_self >= 1
                            and res.available_memory_gib > 0
                            and res.available_memory_gib < 1.2
                        )
                        self_eligible = (not is_large or act_lg_excl_self < max_large) and not mem_blk

                        earlier_eligible = False
                        if self_eligible:
                            for w in waiters_list:
                                if w.get("waiterId") == waiter_id:
                                    break
                                w_large = bool(w.get("isLargeDoc"))
                                w_kind = str(w.get("waitKind") or "slot")
                                if w_kind == "compute_upgrade":
                                    if (not w_large or act_lg_excl_self < max_large) and not mem_blk:
                                        earlier_eligible = True
                                        break
                                elif (
                                    len(recs) < cap
                                    and (not w_large or act_lg_excl_self < max_large)
                                    and not mem_blk
                                ):
                                    earlier_eligible = True
                                    break

                        if self_eligible and not earlier_eligible:
                            state["waiters"] = [w for w in waiters_list if w.get("waiterId") != waiter_id]
                            parent_rec["phase"] = "compute"
                            parent_rec["isLargeDoc"] = is_large
                            parent_rec["estimatedPages"] = pages_n
                            parent_rec["totalBytes"] = bytes_n
                            parent_rec["workerPid"] = my_pid
                            parent_rec["workerPidStartTime"] = my_start_time
                            parent_rec["computeAcquiredWallTs"] = now_wall
                            parent_rec["heartbeatWallTs"] = now_wall
                            return True, ("admitted", len(recs), act_lg_excl_self + (1 if is_large else 0), "")
                        return modified, ("wait", len(recs), act_lg_excl_self, "")

                    if use_file_registry:
                        used_file, file_res = self._with_file_registry(
                            _try_file_promote,
                            fail_closed_on_io_error=True,
                        )
                        assert used_file and isinstance(file_res, tuple)
                        status, active_total, active_large, reason_str = file_res
                        if status == "quarantined":
                            raise ResourceGovernanceUnavailableError(
                                f"Fail-Closed 阻断：资源租约注册表已隔离（{reason_str}），禁止进入重计算阶段"
                            )
                        if status == "parent_missing":
                            # Parent lease was released/missing (e.g., standalone invocation): fall back to full acquire
                            registered_in_file = False
                            break
                        registered_in_file = True
                        admitted = status == "admitted"
                        scope = "cross_process_file_lock"
                    else:
                        local_parent = self._active_leases.get(parent_lid)
                        if local_parent is None or local_parent.released:
                            break
                        act_compute_excl_self = sum(
                            1
                            for lid, x in self._active_leases.items()
                            if lid != parent_lid and x.phase == "compute"
                        )
                        active_large = sum(
                            1
                            for lid, x in self._active_leases.items()
                            if lid != parent_lid and x.phase == "compute" and x.is_large_doc
                        )
                        active_total = len(self._active_leases)
                        mem_blk = (
                            act_compute_excl_self >= 1
                            and res.available_memory_gib > 0
                            and res.available_memory_gib < 1.2
                        )
                        admitted = (not is_large or active_large < max_large) and not mem_blk
                        if admitted:
                            local_parent.phase = "compute"
                            local_parent.is_large_doc = is_large
                            local_parent.estimated_pages = pages_n
                            local_parent.total_bytes = bytes_n
                            local_parent.last_heartbeat_mono = time.monotonic()
                        scope = "in_process"

                    if admitted:
                        registered_in_file = False
                        now = time.monotonic()
                        local_parent = self._active_leases.get(parent_lid)
                        if local_parent is not None:
                            local_parent.phase = "compute"
                            local_parent.is_large_doc = is_large
                            local_parent.estimated_pages = pages_n
                            local_parent.total_bytes = bytes_n
                            local_parent.last_heartbeat_mono = now
                        permit = SlotLease(
                            lease_id=parent_lid,
                            task_kind=task_kind,
                            is_large_doc=is_large,
                            estimated_pages=pages_n,
                            acquired_at=now,
                            queue_wait_ms=0.0,
                            budget_capacity=cap,
                            pid=my_pid,
                            pid_start_time=my_start_time,
                            last_heartbeat_mono=now,
                            governance_scope=scope,
                            phase="compute",
                            parent_lease_id=parent_lid,
                            resource_wait_ms=round((now - started) * 1000.0, 1),
                            total_bytes=bytes_n,
                        )
                        self._cond.notify_all()
                        return permit

                    now_mono = time.monotonic()
                    if on_wait_heartbeat is not None and (last_cb_mono == 0.0 or (now_mono - last_cb_mono) >= 1.5):
                        last_cb_mono = now_mono
                        try:
                            on_wait_heartbeat(now_mono - started)
                        except Exception:
                            pass

                    if deadline is not None:
                        remaining = deadline - now_mono
                        if remaining <= 0:
                            raise QueueTimeoutError(
                                f"重计算资源准入等待超时（等待 {round(now_mono - started, 1)}s > 上限 {queue_timeout_seconds}s，"
                                f"页数={pages_n}，活跃槽位 {active_total}/{cap}，活跃大文档 {active_large}/{max_large}）"
                            )
                        wait_s = min(0.08 if use_file_registry else 0.25, remaining)
                    else:
                        wait_s = 0.08 if use_file_registry else 0.25
                    self._cond.wait(timeout=wait_s)
            finally:
                if registered_in_file:
                    def _remove_waiter(state: dict[str, Any]) -> tuple[bool, None]:
                        before = len(state["waiters"])
                        state["waiters"] = [w for w in state["waiters"] if w.get("waiterId") != waiter_id]
                        return len(state["waiters"]) != before, None

                    self._with_file_registry(_remove_waiter)
                self._cond.notify_all()

        # Fallback if parent lease no longer existed
        effective_pages = max(pages_n, max(20, int(large_doc_page_threshold))) if is_large else pages_n
        permit = self.acquire(
            task_kind=task_kind,
            requested_max_slots=requested_max_slots,
            estimated_pages=effective_pages,
            large_doc_page_threshold=large_doc_page_threshold,
            queue_timeout_seconds=queue_timeout_seconds,
            cancel_event=cancel_event,
            phase="compute",
        )
        permit.resource_wait_ms = permit.queue_wait_ms
        permit.total_bytes = bytes_n
        return permit

    def release_compute_permit(self, permit: SlotLease | None) -> None:
        """Release secondary compute permit, demoting parent fetch lease back to lightweight state."""
        if permit is None or permit.released:
            return
        if not permit.parent_lease_id:
            self.release(permit)
            return
        with self._cond:
            if permit.released:
                return
            permit.released = True
            parent_lid = permit.parent_lease_id
            local_parent = self._active_leases.get(parent_lid)
            if local_parent is not None and not local_parent.released:
                local_parent.phase = "fetch"
                local_parent.is_large_doc = False
                local_parent.last_heartbeat_mono = time.monotonic()

            def _demote(state: dict[str, Any]) -> tuple[bool, None]:
                rec = state["leases"].get(parent_lid)
                if isinstance(rec, dict):
                    rec["phase"] = "fetch"
                    rec["isLargeDoc"] = False
                    rec["workerPid"] = 0
                    rec["workerPidStartTime"] = ""
                    rec["heartbeatWallTs"] = time.time()
                    return True, None
                return False, None

            self._with_file_registry(_demote)
            self._cond.notify_all()

    def renew_lease(
        self,
        lease: SlotLease | None,
        *,
        min_interval_seconds: float = 15.0,
    ) -> bool:
        """Refresh heartbeat timestamp on an active lease so long-running tasks are never prematurely reaped by TTL."""
        if lease is None or lease.released:
            return False
        now_mono = time.monotonic()
        if min_interval_seconds > 0 and (now_mono - lease.last_heartbeat_mono) < min_interval_seconds:
            return False
        with self._cond:
            if lease.released:
                return False
            lease.last_heartbeat_mono = now_mono
            if lease.governance_scope != "cross_process_file_lock":
                return True

            def _touch_hb(state: dict[str, Any]) -> tuple[bool, bool]:
                rec = state["leases"].get(lease.lease_id)
                if isinstance(rec, dict):
                    rec["heartbeatWallTs"] = time.time()
                    return True, True
                return False, False

            ok, renewed = self._with_file_registry(_touch_hb)
            return bool(ok and renewed)

    def upgrade_lease_pages(
        self,
        lease: SlotLease | None,
        estimated_pages: int,
        *,
        large_doc_page_threshold: int = 60,
    ) -> dict[str, Any]:
        """Dynamically record observed page count & large-doc status on an active compute lease without deadlocking.

        Note: Unknown-page batch items should acquire `phase="fetch"` initially and use
        `acquire_compute_permit()` after download to strictly prevent large-doc oversubscription.
        """
        if lease is None or lease.released:
            return {"upgraded": False, "oversubscribed": False, "activeLargeDocs": 0, "maxLargeDocs": 1}
        pages_n = max(0, int(estimated_pages or 0))
        if pages_n <= lease.estimated_pages:
            return {"upgraded": False, "oversubscribed": False, "activeLargeDocs": 0, "maxLargeDocs": 1}
        now_large = pages_n >= max(20, int(large_doc_page_threshold))
        cap, _reason, res = self.resolve_capacity(requested_max=lease.budget_capacity)
        max_large = 1 if (res.effective_cpu_slots <= 8 or (0 < res.effective_memory_gib <= 16.0)) else max(1, cap // 2)
        with self._cond:
            if lease.released:
                return {"upgraded": False, "oversubscribed": False, "activeLargeDocs": 0, "maxLargeDocs": max_large}
            lease.estimated_pages = pages_n
            lease.last_heartbeat_mono = time.monotonic()
            promoted = bool(now_large and not lease.is_large_doc and lease.phase == "compute")
            if promoted:
                lease.is_large_doc = True

            def _mark_pages(state: dict[str, Any]) -> tuple[bool, int]:
                recs = state["leases"]
                rec = recs.get(lease.lease_id)
                modified = False
                if isinstance(rec, dict):
                    rec["estimatedPages"] = pages_n
                    rec["heartbeatWallTs"] = time.time()
                    if str(rec.get("phase") or "compute") == "compute" and now_large and not bool(rec.get("isLargeDoc")):
                        rec["isLargeDoc"] = True
                    modified = True
                active_lg = sum(1 for r in recs.values() if _is_active_compute_large_doc(r))
                return modified, active_lg

            used_file, file_lg = self._with_file_registry(_mark_pages)
            if used_file and isinstance(file_lg, int):
                active_large = file_lg
            else:
                active_large = sum(
                    1 for x in self._active_leases.values() if x.is_large_doc and x.phase == "compute"
                )
            oversubscribed = bool(promoted and active_large > max_large)
            if oversubscribed:
                logger.warning(
                    "GlobalResourceGovernor large-doc oversubscribed after dynamic page upgrade "
                    "(lease=%s pages=%d activeLargeDocs=%d maxLargeDocs=%d); keeping running task alive "
                    "to avoid deadlock and blocking further large-doc admissions.",
                    lease.lease_id,
                    pages_n,
                    active_large,
                    max_large,
                )
            return {
                "upgraded": promoted,
                "oversubscribed": oversubscribed,
                "activeLargeDocs": active_large,
                "maxLargeDocs": max_large,
            }

    def release(self, lease: SlotLease | None) -> None:
        if lease is None:
            return
        with self._cond:
            if not lease.released:
                lease.released = True
                self._active_leases.pop(lease.lease_id, None)
                self._with_file_registry(
                    lambda state: (state["leases"].pop(lease.lease_id, None) is not None, None)
                )
                self._cond.notify_all()


GLOBAL_RESOURCE_GOVERNOR = GlobalResourceGovernor()


# ---------------------------------------------------------------------------
# 5. Granular Timeout Policy & Effective Progress / Stall Tracker
# ---------------------------------------------------------------------------
_OCR_PROGRESS_PAGES_RE = re.compile(r"[（(]\s*(\d+)\s*/\s*(\d+)\s*页\s*[）)]")


def parse_ocr_progress_counts(stage: str, message: str) -> tuple[int, int]:
    """Extract `(completed_ocr_pages, total_ocr_pages)` from OCR progress messages."""
    if str(stage or "").strip() not in {"ocr", "ocr_qr"}:
        return 0, 0
    m = _OCR_PROGRESS_PAGES_RE.search(str(message or ""))
    if not m:
        return 0, 0
    done = int(m.group(1))
    total = int(m.group(2))
    if total <= 0 or done < 0 or done > total:
        return 0, 0
    return done, total


@dataclass(frozen=True)
class GranularTimeoutPolicy:
    queue_timeout_seconds: float = 120.0
    worker_startup_timeout_seconds: float = 45.0
    stage_timeout_seconds: float = 180.0
    progress_stall_timeout_seconds: float = 120.0
    ai_request_timeout_seconds: float = 15.0
    base_task_timeout_seconds: float = 300.0
    per_extra_page_seconds: float = 3.0
    per_scan_page_seconds: float = 8.0
    hard_cap_timeout_seconds: float = 2400.0

    def compute_dynamic_task_timeout(
        self,
        *,
        max_pages: int = 0,
        scan_or_hybrid_pages: int = 0,
        base_pages: int = 30,
    ) -> float:
        base = max(1.0, float(self.base_task_timeout_seconds))
        extra_pages = max(0, int(max_pages) - max(1, int(base_pages)))
        budget = (
            base
            + extra_pages * max(0.0, float(self.per_extra_page_seconds))
            + max(0, int(scan_or_hybrid_pages)) * max(0.0, float(self.per_scan_page_seconds))
        )
        hard_cap = max(base, float(self.hard_cap_timeout_seconds))
        return min(hard_cap, budget)

    def to_dict(self) -> dict[str, float]:
        return {
            "queueTimeoutSeconds": self.queue_timeout_seconds,
            "workerStartupTimeoutSeconds": self.worker_startup_timeout_seconds,
            "stageTimeoutSeconds": self.stage_timeout_seconds,
            "progressStallTimeoutSeconds": self.progress_stall_timeout_seconds,
            "aiRequestTimeoutSeconds": self.ai_request_timeout_seconds,
            "baseTaskTimeoutSeconds": self.base_task_timeout_seconds,
            "perExtraPageSeconds": self.per_extra_page_seconds,
            "perScanPageSeconds": self.per_scan_page_seconds,
            "hardCapTimeoutSeconds": self.hard_cap_timeout_seconds,
        }


def build_timeout_policy_from_settings(settings: Any, *, task_kind: str = "manual") -> GranularTimeoutPolicy:
    if task_kind == "batch":
        base = float(getattr(settings, "batch_item_timeout_seconds", 480) or 480)
        per_page = float(getattr(settings, "batch_item_timeout_per_extra_page_seconds", 3.0) or 3.0)
        per_scan = float(getattr(settings, "batch_item_timeout_per_scan_page_seconds", 8.0) or 8.0)
        hard_cap = float(getattr(settings, "batch_item_timeout_max_seconds", 2400) or 2400)
        queue_t = float(getattr(settings, "batch_queue_timeout_seconds", 300) or 300)
    else:
        base = float(getattr(settings, "compare_task_timeout_seconds", 300) or 300)
        per_page = float(getattr(settings, "compare_timeout_per_extra_page_seconds", 3.0) or 3.0)
        per_scan = float(getattr(settings, "compare_timeout_per_scan_page_seconds", 8.0) or 8.0)
        hard_cap = float(getattr(settings, "compare_timeout_max_seconds", 2400) or 2400)
        queue_t = float(getattr(settings, "compare_queue_timeout_seconds", 120) or 120)

    return GranularTimeoutPolicy(
        queue_timeout_seconds=max(5.0, queue_t),
        worker_startup_timeout_seconds=max(5.0, float(getattr(settings, "worker_startup_timeout_seconds", 45) or 45)),
        stage_timeout_seconds=max(10.0, float(getattr(settings, "compare_stage_timeout_seconds", 180) or 180)),
        progress_stall_timeout_seconds=max(10.0, float(getattr(settings, "compare_progress_stall_timeout_seconds", 120) or 120)),
        ai_request_timeout_seconds=max(3.0, float(getattr(settings, "compare_ai_request_timeout_seconds", 15) or 15)),
        base_task_timeout_seconds=max(10.0, base),
        per_extra_page_seconds=max(0.0, per_page),
        per_scan_page_seconds=max(0.0, per_scan),
        hard_cap_timeout_seconds=max(base, hard_cap),
    )


class ProgressStallTracker:
    """Tracks EFFECTIVE task progress (stage transitions, percent/page increments).

    Bare heartbeat timestamps without a stage change, percent advance, or completed-page increment
    do NOT advance `last_effective_progress_mono`, preventing silent worker livelocks from burning
    the full hard timeout budget.
    """

    def __init__(self, *, started_mono: float | None = None) -> None:
        now = time.monotonic() if started_mono is None else float(started_mono)
        self.started_mono: float = now
        self.worker_ready_mono: float | None = None
        self.current_stage: str = "starting"
        self.stage_entered_mono: float = now
        self.last_effective_progress_mono: float = now
        self.last_percent: int = -1
        self.last_completed_units: int = 0
        self.last_progress_seq: int = 0
        self.last_message: str = ""
        self.max_pages: int = 0
        self.scan_pages: int = 0
        self.resource_wait_seconds: float = 0.0
        self.stage_history: list[dict[str, Any]] = []

    def observe(self, snap: dict[str, Any] | None, *, now_mono: float | None = None) -> bool:
        """Ingest a progress snapshot. Returns True iff EFFECTIVE progress occurred."""
        if not isinstance(snap, dict):
            return False
        now = time.monotonic() if now_mono is None else float(now_mono)
        stage = str(snap.get("stage") or "").strip()
        percent = int(snap.get("percent") or 0)
        seq = int(snap.get("progressSeq") or 0)
        msg = str(snap.get("message") or "")
        parsed_done, parsed_total = parse_ocr_progress_counts(stage, msg)
        completed_units = max(int(snap.get("completedPages") or snap.get("completedUnits") or 0), parsed_done)

        old_p = int(snap.get("oldPages") or snap.get("oldPageCount") or 0)
        new_p = int(snap.get("newPages") or snap.get("newPageCount") or 0)
        if max(old_p, new_p) > self.max_pages:
            self.max_pages = max(old_p, new_p)
        scan_p = max(int(snap.get("ocrPagesTotal") or snap.get("scanPages") or 0), parsed_total)
        if scan_p > self.scan_pages:
            self.scan_pages = scan_p
        rw_sec = float(snap.get("resourceWaitSeconds") or 0.0)
        if rw_sec > self.resource_wait_seconds:
            self.resource_wait_seconds = rw_sec

        if self.worker_ready_mono is None and stage and stage not in {"queued", "starting"}:
            self.worker_ready_mono = now

        effective = False
        if stage and stage != self.current_stage:
            prev_duration_ms = round((now - self.stage_entered_mono) * 1000.0, 1)
            if self.current_stage:
                self.stage_history.append({"stage": self.current_stage, "elapsedMs": prev_duration_ms})
            self.current_stage = stage
            self.stage_entered_mono = now
            effective = True

        if percent > self.last_percent:
            self.last_percent = percent
            effective = True

        if completed_units > self.last_completed_units:
            self.last_completed_units = completed_units
            effective = True

        # Only treat progressSeq as effective if it actually accompanies a new non-heartbeat message
        if seq > self.last_progress_seq and msg and msg != self.last_message and snap.get("eventType") != "heartbeat":
            self.last_progress_seq = seq
            self.last_message = msg
            effective = True
        elif msg:
            self.last_message = msg

        if effective:
            self.last_effective_progress_mono = now
        return effective

    def check_timeout(
        self,
        policy: GranularTimeoutPolicy,
        *,
        now_mono: float | None = None,
    ) -> tuple[str, str, float] | None:
        """Return `(timeout_kind, message, limit_seconds)` if any timeout threshold is breached."""
        now = time.monotonic() if now_mono is None else float(now_mono)
        total_elapsed = now - self.started_mono

        # 1. Worker startup timeout (no first progress snapshot after process submit)
        if self.worker_ready_mono is None and policy.worker_startup_timeout_seconds > 0:
            if total_elapsed > policy.worker_startup_timeout_seconds:
                return (
                    "worker_startup_timeout",
                    f"Worker 启动超时（{total_elapsed:.1f}s > {policy.worker_startup_timeout_seconds:.0f}s，未收到首个阶段回传）",
                    policy.worker_startup_timeout_seconds,
                )

        # 1b. Secondary heavy-compute admission wait (`resource_wait`) is governed by queue_timeout_seconds,
        # not by progress_stall_timeout_seconds, so waiting for a sibling large doc never triggers a false stall.
        stage_elapsed = now - self.stage_entered_mono
        if self.current_stage == "resource_wait":
            rw_limit = max(10.0, float(policy.queue_timeout_seconds))
            if stage_elapsed > rw_limit:
                return (
                    "resource_wait_timeout",
                    f"重计算资源准入等待超时（等待 {stage_elapsed:.1f}s > 队列上限 {rw_limit:.0f}s，页数={self.max_pages}）",
                    rw_limit,
                )
            if total_elapsed > policy.hard_cap_timeout_seconds:
                return (
                    "task_timeout",
                    f"任务总耗时超过硬上限（{total_elapsed:.1f}s > {policy.hard_cap_timeout_seconds:.0f}s，阶段 resource_wait）",
                    policy.hard_cap_timeout_seconds,
                )
            return None

        # 2. Effective progress stall timeout
        stall_sec = now - self.last_effective_progress_mono
        if policy.progress_stall_timeout_seconds > 0 and stall_sec > policy.progress_stall_timeout_seconds:
            return (
                "progress_stall_timeout",
                f"任务无有效进展超时（阶段 {self.current_stage}，停滞 {stall_sec:.1f}s > {policy.progress_stall_timeout_seconds:.0f}s，进度 {max(0, self.last_percent)}%）",
                policy.progress_stall_timeout_seconds,
            )

        # 3. Single-stage timeout (scale by both page count and OCR scan page count for heavy stages,
        # capped at dynamic task budget; truly hung workers are caught much earlier by progress_stall_timeout).
        dyn_task_limit = policy.compute_dynamic_task_timeout(
            max_pages=self.max_pages,
            scan_or_hybrid_pages=self.scan_pages,
        )
        stage_limit = float(policy.stage_timeout_seconds)
        if self.current_stage in {"ocr", "ocr_qr"}:
            extra_page_bonus = max(0, self.max_pages - 30) * max(0.0, float(policy.per_extra_page_seconds))
            scan_bonus = max(0, self.scan_pages) * max(0.0, float(policy.per_scan_page_seconds))
            stage_limit = min(dyn_task_limit, stage_limit + extra_page_bonus + scan_bonus)
        elif self.current_stage in {"compare", "visual"} and self.max_pages > 30:
            stage_limit = min(
                dyn_task_limit,
                stage_limit + (self.max_pages - 30) * max(0.0, float(policy.per_extra_page_seconds)),
            )
        if stage_limit > 0 and stage_elapsed > stage_limit:
            scan_clause = f"，OCR页数={self.scan_pages}" if self.scan_pages > 0 else ""
            return (
                "stage_timeout",
                f"单阶段执行超时（阶段 {self.current_stage} 耗时 {stage_elapsed:.1f}s > {stage_limit:.0f}s，页数={self.max_pages}{scan_clause}）",
                stage_limit,
            )

        # 4. Dynamic task timeout with hard cap (exclude explicit secondary resource_wait from exec budget)
        exec_elapsed = max(0.0, total_elapsed - self.resource_wait_seconds)
        if exec_elapsed > dyn_task_limit or total_elapsed > policy.hard_cap_timeout_seconds:
            return (
                "task_timeout",
                f"任务总执行超时（执行 {exec_elapsed:.1f}s / 总计 {total_elapsed:.1f}s > 动态预算 {dyn_task_limit:.0f}s / 硬上限 {policy.hard_cap_timeout_seconds:.0f}s，最后阶段 {self.current_stage}）",
                dyn_task_limit,
            )
        return None


# ---------------------------------------------------------------------------
# 6. Process Resource Telemetry & Clean Process-Tree Termination
# ---------------------------------------------------------------------------
def collect_process_metrics() -> dict[str, Any]:
    """Low-overhead, PII-free snapshot of current process CPU, RSS, peak RSS, threads, ctx switches, swap."""
    rss_mb = 0.0
    peak_rss_mb = 0.0
    swap_mb = 0.0
    threads = 0
    vol_cs = 0
    invol_cs = 0

    if sys.platform == "linux":
        status_txt = _read_text_safe("/proc/self/status")
        for line in status_txt.splitlines():
            if line.startswith("VmRSS:"):
                rss_mb = int(line.split()[1]) / 1024.0
            elif line.startswith("VmHWM:"):
                peak_rss_mb = int(line.split()[1]) / 1024.0
            elif line.startswith("VmSwap:"):
                swap_mb = int(line.split()[1]) / 1024.0
            elif line.startswith("Threads:"):
                threads = int(line.split()[1])
            elif line.startswith("voluntary_ctxt_switches:"):
                vol_cs = int(line.split()[1])
            elif line.startswith("nonvoluntary_ctxt_switches:"):
                invol_cs = int(line.split()[1])
    elif sys.platform == "win32":
        try:
            import ctypes

            class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = _PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
            proc = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(proc, ctypes.byref(pmc), pmc.cb):
                rss_mb = pmc.WorkingSetSize / (1024.0 * 1024.0)
                peak_rss_mb = pmc.PeakWorkingSetSize / (1024.0 * 1024.0)
        except Exception:
            pass

    cpu_user_s = 0.0
    cpu_sys_s = 0.0
    if resource is not None:
        try:
            ru = resource.getrusage(resource.RUSAGE_SELF)
            cpu_user_s = float(ru.ru_utime)
            cpu_sys_s = float(ru.ru_stime)
            if peak_rss_mb <= 0.0 and ru.ru_maxrss > 0:
                peak_rss_mb = ru.ru_maxrss / (1024.0 * 1024.0) if sys.platform == "darwin" else ru.ru_maxrss / 1024.0
        except Exception:
            pass

    return {
        "pid": os.getpid(),
        "rssMb": round(rss_mb, 2),
        "peakRssMb": round(peak_rss_mb, 2),
        "swapMb": round(swap_mb, 2),
        "threads": threads,
        "cpuUserS": round(cpu_user_s, 3),
        "cpuSysS": round(cpu_sys_s, 3),
        "volCtxSwitches": vol_cs,
        "involCtxSwitches": invol_cs,
    }


def _linux_descendant_pids(root_pid: int) -> list[int]:
    """Collect descendant PIDs via /proc without external dependencies."""
    if sys.platform != "linux" or root_pid <= 1:
        return []
    children_map: dict[int, list[int]] = {}
    proc_dir = Path("/proc")
    try:
        for entry in proc_dir.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
                rparen = stat_txt.rfind(")")
                if rparen < 0:
                    continue
                fields = stat_txt[rparen + 2 :].split()
                if len(fields) >= 2:
                    ppid = int(fields[1])
                    children_map.setdefault(ppid, []).append(pid)
            except OSError:
                continue
    except OSError:
        return []

    out: list[int] = []
    stack = list(children_map.get(root_pid, []))
    seen: set[int] = {root_pid}
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        out.append(cur)
        stack.extend(children_map.get(cur, []))
    return out


def terminate_process_tree(pid: int | None, *, grace_seconds: float = 0.25) -> None:
    """Hard-terminate a worker PID and any spawned descendant processes cleanly."""
    if not pid or pid <= 1 or pid == os.getpid():
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(int(pid))],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception:
            pass
        return

    descendants = _linux_descendant_pids(int(pid))
    targets = list(reversed(descendants)) + [int(pid)]
    for tpid in targets:
        try:
            os.kill(tpid, signal.SIGTERM)
        except OSError:
            pass
    if grace_seconds > 0:
        time.sleep(min(0.5, grace_seconds))
    for tpid in targets:
        try:
            os.kill(tpid, signal.SIGKILL)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 7. Shared TaskExecutionContext
# ---------------------------------------------------------------------------
@dataclass
class TaskExecutionContext:
    task_id: str
    task_kind: str  # "manual" | "batch"
    compare_mode: str = "FULL_COMPARE"
    host_resources: HostResourceSnapshot = field(default_factory=detect_host_resources)
    effective_concurrency: int = 1
    concurrency_reason: str = "auto"
    queue_wait_ms: float = 0.0
    worker_startup_ms: float = 0.0
    effective_env: dict[str, str] = field(default_factory=dict)
    timeout_policy: GranularTimeoutPolicy = field(default_factory=GranularTimeoutPolicy)

    def to_telemetry_dict(self) -> dict[str, Any]:
        return {
            "taskId": self.task_id,
            "taskKind": self.task_kind,
            "compareMode": self.compare_mode,
            "effectiveConcurrency": self.effective_concurrency,
            "concurrencyReason": self.concurrency_reason,
            "queueWaitMs": round(self.queue_wait_ms, 1),
            "workerStartupMs": round(self.worker_startup_ms, 1),
            "hostResources": self.host_resources.to_dict(),
            "timeoutPolicy": self.timeout_policy.to_dict(),
            "effectiveRuntimeEnv": {
                k: v
                for k, v in self.effective_env.items()
                if k
                in {
                    "OCR_ENGINE_PREFERENCE",
                    "OCR_DET_MAX_SIDE_LEN",
                    "PDF_COMPARE_MODE",
                    "PADDLE_OCR_CPU_THREADS",
                    "PDF_COMPARE_WORKER_THREADS",
                    "PDF_COMPARE_EXTRACT_THREADS",
                    "OMP_NUM_THREADS",
                    "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS",
                    "OPENCV_FOR_THREADS_NUM",
                    "PDF_COMPARE_NATIVE_ROI_FAST",
                    "PDF_COMPARE_SKIP_UNCHANGED_HYBRID_OCR",
                }
            },
        }
