from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor
import gc
import json
import multiprocessing
import os
import queue
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.pdf_compare import PdfCompareTaskRow
from app.services import model_scene
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.records import ApiError

MAX_BYTES = 40 * 1024 * 1024
TASK_ID = re.compile(r"^PC-[0-9A-F]{8}$")
REVIEW_STATUSES = {"unreviewed", "confirmed", "rejected"}
def _host_memory_gib() -> float:
    """Best-effort effective host/cgroup RAM in GiB (cgroup v1/v2, Linux /proc/meminfo, Windows)."""
    try:
        from app.services.execution_governance import detect_host_resources

        return float(detect_host_resources().effective_memory_gib)
    except Exception:
        return 0.0


def _resolve_compare_max_slots(
    configured: int = 0,
    *,
    cpu_count: int | None = None,
    mem_gib: float | None = None,
) -> int:
    """Resolve interactive worker concurrency; <=4 effective cores or <=10GiB defaults to 1 slot."""
    eff = int(configured or 0)
    if eff <= 0:
        env_raw = (os.environ.get("COMPARE_MAX_CONCURRENCY") or "").strip()
        if env_raw:
            try:
                eff = int(env_raw)
            except ValueError:
                eff = 0
    if eff > 0:
        return max(1, min(4, eff))
    from app.services.execution_governance import (
        HostResourceSnapshot,
        detect_host_resources,
        resolve_dynamic_concurrency,
    )

    res = detect_host_resources()
    if cpu_count is not None or mem_gib is not None:
        c = max(1, int(cpu_count)) if cpu_count is not None else res.effective_cpu_slots
        m = float(mem_gib) if mem_gib is not None else res.effective_memory_gib
        res = HostResourceSnapshot(
            host_cpus=c,
            effective_cpus=float(c),
            effective_cpu_slots=c,
            host_memory_gib=m,
            effective_memory_gib=m,
            available_memory_gib=m if m > 0 else res.available_memory_gib,
            swap_total_gib=res.swap_total_gib,
            swap_free_gib=res.swap_free_gib,
            cgroup_version=res.cgroup_version,
            cpu_limited_by_cgroup=False,
            memory_limited_by_cgroup=False,
        )
    conc, _reason = resolve_dynamic_concurrency(0, resources=res, max_cap=4)
    return conc


_MAX_WARM_SLOTS = _resolve_compare_max_slots(0)
_EXECUTOR = ThreadPoolExecutor(max_workers=max(2, _MAX_WARM_SLOTS), thread_name_prefix="pdf-compare")
_CANCEL_LOCK = threading.Lock()
_CANCELLED: set[str] = set()
_ACTIVE_PROCS: dict[str, Any] = {}
_QUEUED_FUTURES: dict[str, Any] = {}


def _current_rss_mb() -> float:
    """Best-effort current resident set size in MiB without external dependencies."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            # The Windows pseudo-handle -1 always denotes the current process.
            if ctypes.windll.kernel32.K32GetProcessMemoryInfo(
                wintypes.HANDLE(-1), ctypes.byref(counters), counters.cb
            ):
                return counters.WorkingSetSize / (1024.0 * 1024.0)
            return 0.0
        if sys.platform.startswith("linux"):
            statm = Path("/proc/self/statm").read_text(encoding="ascii").split()
            if len(statm) >= 2:
                return (int(statm[1]) * os.sysconf("SC_PAGE_SIZE")) / (1024.0 * 1024.0)
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # macOS reports bytes; Linux/BSD report KiB.
        divisor = (1024.0 * 1024.0) if sys.platform == "darwin" else 1024.0
        return float(usage) / divisor
    except Exception:
        return 0.0


def _check_pdf_page_limit(old_bytes: bytes, new_bytes: bytes, settings: Settings) -> None:
    max_pages = int(getattr(settings, "compare_max_pages", 300) or 0)
    if max_pages <= 0:
        return
    for raw in (old_bytes, new_bytes):
        if not raw or b"%PDF" not in raw[:1024]:
            continue
        try:
            doc = pymupdf.open(stream=raw, filetype="pdf")
            try:
                if doc.page_count > max_pages:
                    raise ApiError(
                        413,
                        "too_many_pages",
                        f"单个 PDF 页数超过上限（{doc.page_count} > {max_pages} 页）",
                    )
            finally:
                doc.close()
        except ApiError:
            raise
        except Exception:
            # Corrupt or encrypted PDFs proceed to fail-closed INCOMPLETE verdict in engine.
            continue


_PROGRESS_STAGE_LABELS: dict[str, str] = {
    "queued": "任务排队调度",
    "starting_engine": "启动隔离子进程",
    "read_files": "读取双版 PDF 原件",
    "extract": "解析文档结构与文本层",
    "ocr_qr": "扫描页 OCR 与二维码识别",
    "ocr": "扫描页 OCR 与二维码识别",
    "match": "全局页面序列对齐",
    "align_diff": "文本与表格结构化比对",
    "visual_verify": "OCR 像素级视觉复核",
    "visual_compare": "全页配准与局部视觉比对",
    "finalize": "核验结论与核心字段生成",
    "llm_assist": "AI 基座兜底核对",
}


def _canonical_progress_stage(stage: str) -> str:
    norm = str(stage or "").strip()
    if norm == "ocr":
        return "ocr_qr"
    return norm or "running"


def _execute_compare_job_files(
    *,
    old_path_str: str,
    new_path_str: str,
    task_id: str,
    old_name: str,
    new_name: str,
    heatmap_dir_str: str,
    document_type: str | None,
    llm_cfg: dict[str, Any] | None,
    llm_enabled: bool | None,
    out_json_path_str: str,
    progress_json_path_str: str,
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> None:
    progress_path = Path(progress_json_path_str)
    progress_seq = 0
    observed_ocr_pages_total = 0
    job_started_mono = time.monotonic()
    job_started_iso = datetime.now(timezone.utc).isoformat()
    steps: list[dict[str, Any]] = []
    step_start_mono: dict[str, float] = {}

    def _write_progress(stage: str, message: str, percent: int) -> None:
        nonlocal progress_seq, observed_ocr_pages_total
        progress_seq += 1
        now_mono = time.monotonic()
        now_iso = datetime.now(timezone.utc).isoformat()
        canon = _canonical_progress_stage(stage)
        label = _PROGRESS_STAGE_LABELS.get(canon, canon)
        clean_msg = str(message or "").strip()
        pct = max(0, min(100, int(percent)))

        if steps and steps[-1]["stage"] == canon:
            active = steps[-1]
            active["message"] = clean_msg
            active["percent"] = pct
            active["updatedAt"] = now_iso
            active["elapsedMs"] = int(round(max(0.0, (now_mono - step_start_mono.get(canon, now_mono)) * 1000.0)))
            if clean_msg:
                updates = active["updates"]
                if not updates or updates[-1] != clean_msg:
                    updates.append(clean_msg)
                    if len(updates) > 6:
                        del updates[:-6]
        else:
            if steps and steps[-1]["status"] == "running":
                prev = steps[-1]
                prev_stage = prev["stage"]
                prev["status"] = "completed"
                prev["finishedAt"] = now_iso
                prev["updatedAt"] = now_iso
                prev["elapsedMs"] = int(round(max(0.0, (now_mono - step_start_mono.get(prev_stage, now_mono)) * 1000.0)))
            step_start_mono[canon] = now_mono
            steps.append(
                {
                    "stage": canon,
                    "label": label,
                    "status": "running",
                    "message": clean_msg,
                    "percent": pct,
                    "startedAt": now_iso,
                    "updatedAt": now_iso,
                    "finishedAt": None,
                    "elapsedMs": 0,
                    "updates": [clean_msg] if clean_msg else [],
                }
            )

        try:
            from app.services.execution_governance import parse_ocr_progress_counts

            ocr_done, ocr_total = parse_ocr_progress_counts(canon, clean_msg)
            if ocr_total > observed_ocr_pages_total:
                observed_ocr_pages_total = ocr_total
            payload_obj: dict[str, Any] = {
                "stage": canon,
                "label": label,
                "message": clean_msg,
                "percent": pct,
                "progressSeq": progress_seq,
                "pid": os.getpid(),
                "startedAt": job_started_iso,
                "updatedAt": now_iso,
                "elapsedMs": int(round(max(0.0, (now_mono - job_started_mono) * 1000.0))),
                "steps": steps,
            }
            if ocr_total > 0:
                payload_obj["completedPages"] = ocr_done
            if observed_ocr_pages_total > 0:
                payload_obj["ocrPagesTotal"] = observed_ocr_pages_total
            payload = json.dumps(payload_obj, ensure_ascii=False)
            tmp = progress_path.with_name(f".{progress_path.name}.{os.getpid()}.tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, progress_path)
        except Exception:
            pass

    _write_progress("starting_engine", "已加载独立比对工作进程，准备读取双版原件...", 2)
    old_bytes = Path(old_path_str).read_bytes()
    new_bytes = Path(new_path_str).read_bytes()
    old_kb = max(1, round(len(old_bytes) / 1024))
    new_kb = max(1, round(len(new_bytes) / 1024))
    _write_progress(
        "read_files",
        f"已读取基准文档「{old_name}」({old_kb} KB) 与目标文档「{new_name}」({new_kb} KB)",
        4,
    )
    result = compare_pdf_bytes(
        old_bytes,
        new_bytes,
        task_id=task_id,
        old_name=old_name,
        new_name=new_name,
        heatmap_dir=Path(heatmap_dir_str),
        document_type=document_type,
        include_core_checks=True,
        save_heatmaps_only_on_diff=True,
        llm_assist_config=llm_cfg,
        llm_enabled=llm_enabled,
        progress_callback=_write_progress,
        verification_mode=verification_mode,
        document_profile=document_profile,
    )
    Path(out_json_path_str).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def _compare_pdf_subprocess_entry(
    old_path_str: str,
    new_path_str: str,
    task_id: str,
    old_name: str,
    new_name: str,
    heatmap_dir_str: str,
    document_type: str | None,
    llm_cfg: dict[str, Any] | None,
    llm_enabled: bool | None,
    out_json_path_str: str,
    err_txt_path_str: str,
    progress_json_path_str: str,
    ocr_engine_preference: str = "",
    ai_gateway: Any = None,
    runtime_env: dict[str, str] | None = None,
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> None:
    """One-shot isolated OS child process for interactive single-document PDF comparison."""
    from app.services.execution_governance import apply_worker_runtime_env

    model_scene.use_worker_gateway(ai_gateway)
    try:
        if isinstance(runtime_env, dict) and runtime_env:
            apply_worker_runtime_env(runtime_env)
        pref = str(ocr_engine_preference or "").strip()
        if pref and not os.environ.get("OCR_ENGINE_PREFERENCE"):
            os.environ["OCR_ENGINE_PREFERENCE"] = pref
        _execute_compare_job_files(
            old_path_str=old_path_str,
            new_path_str=new_path_str,
            task_id=task_id,
            old_name=old_name,
            new_name=new_name,
            heatmap_dir_str=heatmap_dir_str,
            document_type=document_type,
            llm_cfg=llm_cfg,
            llm_enabled=llm_enabled,
            out_json_path_str=out_json_path_str,
            progress_json_path_str=progress_json_path_str,
            verification_mode=verification_mode,
            document_profile=document_profile,
        )
    except BaseException as exc:  # noqa: BLE001
        try:
            Path(err_txt_path_str).write_text(
                f"{type(exc).__name__}: {str(exc)[:400]}",
                encoding="utf-8",
            )
        except Exception:
            pass
        raise


def _warm_compare_worker_loop(conn: Any, ai_gateway: Any = None) -> None:
    """Persistent isolated spawn worker reusing PaddleOCR/RapidOCR models across tasks."""
    from app.services.execution_governance import apply_worker_runtime_env

    model_scene.use_worker_gateway(ai_gateway)
    try:
        try:
            conn.send({"ready": True, "pid": os.getpid()})
        except OSError:
            return
        while True:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                break
            if not isinstance(msg, dict):
                break
            cmd = str(msg.get("cmd") or "")
            if cmd == "shutdown":
                break
            rt_env = msg.get("runtime_env")
            if isinstance(rt_env, dict) and rt_env:
                apply_worker_runtime_env(rt_env)
            pref = str(msg.get("ocr_engine_preference") or "").strip()
            if pref and not os.environ.get("OCR_ENGINE_PREFERENCE"):
                os.environ["OCR_ENGINE_PREFERENCE"] = pref
            if cmd == "warmup":
                try:
                    from app.services.pdf_compare.ocr_qr import _ocr_engine

                    _ocr_engine()
                except Exception:
                    pass
                try:
                    conn.send({"ok": True, "rss_mb": _current_rss_mb()})
                except OSError:
                    break
                continue
            if cmd != "run":
                try:
                    conn.send({"ok": False, "error": f"unknown_cmd:{cmd}"})
                except OSError:
                    break
                continue

            err_txt_path_str = str(msg.get("err_txt_path_str") or "")
            try:
                _execute_compare_job_files(
                    old_path_str=str(msg["old_path_str"]),
                    new_path_str=str(msg["new_path_str"]),
                    task_id=str(msg["task_id"]),
                    old_name=str(msg["old_name"]),
                    new_name=str(msg["new_name"]),
                    heatmap_dir_str=str(msg["heatmap_dir_str"]),
                    document_type=msg.get("document_type"),
                    llm_cfg=msg.get("llm_cfg"),
                    llm_enabled=msg.get("llm_enabled"),
                    out_json_path_str=str(msg["out_json_path_str"]),
                    progress_json_path_str=str(msg["progress_json_path_str"]),
                    verification_mode=msg.get("verification_mode"),
                    document_profile=msg.get("document_profile"),
                )
                gc.collect()
                conn.send({"ok": True, "rss_mb": _current_rss_mb()})
            except BaseException as exc:  # noqa: BLE001
                err_text = f"{type(exc).__name__}: {str(exc)[:400]}"
                if err_txt_path_str:
                    try:
                        Path(err_txt_path_str).write_text(err_text, encoding="utf-8")
                    except Exception:
                        pass
                try:
                    conn.send({"ok": False, "error": err_text, "rss_mb": _current_rss_mb()})
                except OSError:
                    break
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    break
    finally:
        try:
            conn.close()
        except Exception:
            pass


class _WarmCompareSlot:
    """Single-worker isolated subprocess slot supporting warm reuse and hard-kill recovery."""

    def __init__(self, slot_id: int) -> None:
        self.slot_id = slot_id
        self.proc: Any = None
        self.conn: Any = None
        self.tasks_completed: int = 0

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.is_alive() and self.conn is not None

    def ensure_started(
        self,
        *,
        startup_timeout: float = 30.0,
        cancel_check: Any = None,
        on_wait: Any = None,
    ) -> None:
        if self.is_alive():
            return
        self.close(graceful=False)
        mp_ctx = multiprocessing.get_context("spawn")
        parent_conn, child_conn = mp_ctx.Pipe(duplex=True)
        proc = mp_ctx.Process(
            target=_warm_compare_worker_loop,
            args=(child_conn, model_scene.gateway_for_worker()),
            daemon=True,
            name=f"pdf-compare-worker-{self.slot_id}",
        )
        proc.start()
        child_conn.close()
        self.proc = proc
        self.conn = parent_conn
        self.tasks_completed = 0

        # Wait for explicit startup readiness handshake so broken/hung spawns fail fast
        # instead of occupying a concurrency slot until the full comparison stall timeout.
        deadline = time.monotonic() + max(5.0, float(startup_timeout))
        while True:
            if callable(cancel_check) and cancel_check():
                self.kill_and_reset()
                raise InterruptedError("任务已取消")
            if parent_conn.poll(0.15):
                try:
                    hello = parent_conn.recv()
                except (EOFError, OSError) as exc:
                    exitcode = proc.exitcode
                    self.kill_and_reset()
                    raise RuntimeError(f"比对隔离子进程启动握手失败（exitcode={exitcode}）") from exc
                if isinstance(hello, dict) and hello.get("ready"):
                    return
                self.kill_and_reset()
                raise RuntimeError("比对隔离子进程启动握手协议异常")
            if callable(on_wait):
                try:
                    on_wait()
                except Exception:
                    pass
            if not proc.is_alive():
                exitcode = proc.exitcode
                self.kill_and_reset()
                raise RuntimeError(f"比对隔离子进程启动失败（exitcode={exitcode}）")
            if time.monotonic() >= deadline:
                self.kill_and_reset()
                raise TimeoutError(
                    f"比对隔离子进程初始化超时（超过 {int(startup_timeout)} 秒），已强制终止"
                )

    def kill_and_reset(self) -> None:
        from app.services.execution_governance import terminate_process_tree

        proc = self.proc
        conn = self.conn
        self.proc = None
        self.conn = None
        self.tasks_completed = 0
        if proc is not None:
            try:
                if proc.is_alive():
                    terminate_process_tree(getattr(proc, "pid", None), grace_seconds=0.15)
                    proc.kill()
                proc.join(timeout=2.0)
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def close(self, *, graceful: bool = True) -> None:
        proc = self.proc
        conn = self.conn
        self.proc = None
        self.conn = None
        self.tasks_completed = 0
        if graceful and proc is not None and proc.is_alive() and conn is not None:
            try:
                conn.send({"cmd": "shutdown"})
                proc.join(timeout=2.0)
            except Exception:
                pass
        if proc is not None:
            try:
                if proc.is_alive():
                    proc.kill()
                proc.join(timeout=1.5)
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


class _WarmComparePool:
    """Bounded per-slot pool of persistent spawn worker processes."""

    def __init__(self, max_slots: int = _MAX_WARM_SLOTS) -> None:
        self._max_slots = max(1, int(max_slots))
        self._lock = threading.Lock()
        self._slots: list[_WarmCompareSlot] = []
        self._avail: queue.Queue[_WarmCompareSlot] = queue.Queue()
        self._prewarm_abort = threading.Event()
        self._prewarming = False

    def acquire(
        self,
        max_slots: int | None = None,
        *,
        timeout: float | None = None,
        cancel_check: Any = None,
        on_wait: Any = None,
        is_prewarm: bool = False,
    ) -> _WarmCompareSlot:
        effective_max = self._max_slots if max_slots is None else max(1, int(max_slots))
        try:
            return self._avail.get_nowait()
        except queue.Empty:
            pass
        with self._lock:
            if len(self._slots) < effective_max:
                slot = _WarmCompareSlot(len(self._slots))
                self._slots.append(slot)
                return slot
            if not is_prewarm and self._prewarming:
                # Yield immediately to real user comparison tasks instead of blocking behind prewarm.
                self._prewarm_abort.set()

        deadline = (time.monotonic() + max(1.0, float(timeout))) if timeout is not None else None
        while True:
            if callable(cancel_check) and cancel_check():
                raise InterruptedError("任务已取消")
            if not is_prewarm and self._prewarming:
                self._prewarm_abort.set()
            wait_step = 0.25
            if deadline is not None:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError("等待比对隔离子进程槽位超时，已释放排队资源")
                wait_step = min(wait_step, rem)
            try:
                return self._avail.get(timeout=wait_step)
            except queue.Empty:
                if callable(on_wait):
                    try:
                        on_wait()
                    except Exception:
                        pass

    def release(self, slot: _WarmCompareSlot) -> None:
        self._avail.put(slot)

    def prewarm_one(
        self,
        *,
        ocr_engine_preference: str = "",
        max_slots: int | None = None,
        runtime_env: dict[str, str] | None = None,
    ) -> None:
        slot: _WarmCompareSlot | None = None
        try:
            self._prewarm_abort.clear()
            with self._lock:
                self._prewarming = True
            slot = self.acquire(max_slots=max_slots, timeout=2.0, is_prewarm=True)
            if self._prewarm_abort.is_set():
                return
            slot.ensure_started(
                startup_timeout=25.0,
                cancel_check=self._prewarm_abort.is_set,
            )
            assert slot.conn is not None
            slot.conn.send(
                {
                    "cmd": "warmup",
                    "ocr_engine_preference": ocr_engine_preference,
                    "runtime_env": dict(runtime_env or {}),
                }
            )
            warmup_deadline = time.monotonic() + 30.0
            while time.monotonic() < warmup_deadline:
                if self._prewarm_abort.is_set():
                    slot.kill_and_reset()
                    return
                if slot.conn.poll(0.25):
                    slot.conn.recv()
                    return
                if slot.proc is None or not slot.proc.is_alive():
                    slot.kill_and_reset()
                    return
            slot.kill_and_reset()
        except Exception:
            if slot is not None:
                slot.kill_and_reset()
        finally:
            with self._lock:
                self._prewarming = False
            if slot is not None:
                self.release(slot)

    def shutdown(self) -> None:
        with self._lock:
            slots = list(self._slots)
        for slot in slots:
            slot.close(graceful=True)


_WARM_POOL = _WarmComparePool(max_slots=_MAX_WARM_SLOTS)


def shutdown_compare_workers() -> None:
    """Gracefully stop any warm interactive comparison worker subprocesses."""
    _WARM_POOL.shutdown()


def prewarm_compare_worker_async(settings: Settings) -> None:
    """Start and warm one background compare worker slot so first OCR avoids cold model load."""
    if not _can_use_compare_subprocess(settings):
        return
    if not bool(getattr(settings, "compare_worker_reuse", True)):
        return
    if not bool(getattr(settings, "compare_worker_prewarm", True)):
        return
    from app.services.execution_governance import build_worker_runtime_env

    pref = str(getattr(settings, "ocr_engine_preference", "") or "").strip()
    max_slots = _resolve_compare_max_slots(int(getattr(settings, "compare_max_concurrency", 0) or 0))
    rt_env = build_worker_runtime_env(settings, effective_concurrency=max_slots)
    t = threading.Thread(
        target=_WARM_POOL.prewarm_one,
        kwargs={"ocr_engine_preference": pref, "max_slots": max_slots, "runtime_env": rt_env},
        daemon=True,
        name="pdf-compare-prewarm",
    )
    t.start()


atexit.register(shutdown_compare_workers)


def _can_use_compare_subprocess(settings: Settings) -> bool:
    if not bool(getattr(settings, "compare_use_subprocess", True)):
        return False
    if getattr(compare_pdf_bytes, "__module__", "") != "app.services.pdf_compare.engine":
        return False
    if "pytest" in sys.modules and not bool(getattr(settings, "_force_subprocess_in_test", False)):
        return False
    return True


def _read_compare_progress_json(progress_path: Path) -> dict[str, Any] | None:
    if not progress_path.is_file():
        return None
    try:
        raw = json.loads(progress_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except Exception:
        return None


def _quick_estimate_pages(old_path: Path, new_path: Path) -> int:
    pages = 0
    for p in (old_path, new_path):
        try:
            doc = pymupdf.open(str(p))
            try:
                pages = max(pages, int(doc.page_count))
            finally:
                doc.close()
        except Exception:
            continue
    return pages


def _is_cancelled_cross_process(db_engine: Any, task_id: str) -> bool:
    """Check in-memory cancel registry first, then shared DB for cross-process cancellation."""
    if _is_cancelled(task_id):
        return True
    if db_engine is None:
        return False
    try:
        from sqlalchemy.orm import sessionmaker as _sm

        with _sm(bind=db_engine, autoflush=False, autocommit=False)() as probe_sess:
            row_vals = probe_sess.execute(
                select(PdfCompareTaskRow.status, PdfCompareTaskRow.cancel_requested_at)
                .where(PdfCompareTaskRow.id == task_id)
            ).one_or_none()
            if row_vals is not None:
                st, req_at = row_vals
                if str(st or "").strip().lower() == "cancelled" or req_at is not None:
                    with _CANCEL_LOCK:
                        _CANCELLED.add(task_id)
                    return True
    except Exception:
        pass
    return False


def _run_compare_in_warm_worker(
    *,
    settings: Settings,
    task_id: str,
    old_path: Path,
    new_path: Path,
    old_name: str,
    new_name: str,
    heatmap_dir: Path,
    document_type: str | None,
    llm_cfg: dict[str, Any] | None,
    llm_enabled: bool | None,
    verification_mode: str | None = None,
    document_profile: str | None = None,
    db_engine: Any = None,
) -> dict[str, Any]:
    from app.services.execution_governance import (
        GLOBAL_RESOURCE_GOVERNOR,
        ProgressStallTracker,
        build_timeout_policy_from_settings,
        build_worker_runtime_env,
    )

    timeout_sec = max(1, int(getattr(settings, "compare_task_timeout_seconds", 480) or 480))
    timeout_policy = build_timeout_policy_from_settings(settings, task_kind="manual")
    max_tasks = max(1, int(getattr(settings, "compare_worker_max_tasks", 24) or 24))
    raw_rss_limit = getattr(settings, "compare_worker_rss_recycle_mb", 2048)
    rss_limit_mb = max(0, int(2048 if raw_rss_limit is None else raw_rss_limit))
    max_slots = _resolve_compare_max_slots(int(getattr(settings, "compare_max_concurrency", 0) or 0))
    ocr_engine_pref = str(getattr(settings, "ocr_engine_preference", "") or "").strip()
    runtime_env = build_worker_runtime_env(settings, effective_concurrency=max_slots)
    est_pages = _quick_estimate_pages(old_path, new_path)
    out_json_path = old_path.parent / "_compare_result.tmp.json"
    err_txt_path = old_path.parent / "_compare_error.tmp.txt"
    progress_json_path = old_path.parent / "_compare_progress.tmp.json"

    lease = GLOBAL_RESOURCE_GOVERNOR.acquire(
        task_kind="manual",
        requested_max_slots=max_slots,
        estimated_pages=est_pages,
        large_doc_page_threshold=int(getattr(settings, "compare_large_doc_page_threshold", 60) or 60),
        queue_timeout_seconds=timeout_policy.queue_timeout_seconds,
    )
    slot: _WarmCompareSlot | None = None
    try:
        if _is_cancelled(task_id):
            raise InterruptedError("任务已取消")
        slot_wait_timeout = min(30.0, float(timeout_policy.queue_timeout_seconds))
        slot = _WARM_POOL.acquire(
            max_slots=max_slots,
            timeout=slot_wait_timeout,
            cancel_check=lambda: _is_cancelled(task_id),
            on_wait=lambda: GLOBAL_RESOURCE_GOVERNOR.renew_lease(lease),
        )
        started = time.monotonic()
        tracker = ProgressStallTracker(started_mono=started)
        tracker.max_pages = est_pages
        if _is_cancelled(task_id):
            raise InterruptedError("任务已取消")
        if slot.tasks_completed >= max_tasks:
            slot.close(graceful=True)
        slot.ensure_started(
            startup_timeout=min(30.0, float(timeout_sec)),
            cancel_check=lambda: _is_cancelled(task_id),
            on_wait=lambda: GLOBAL_RESOURCE_GOVERNOR.renew_lease(lease),
        )
        with _CANCEL_LOCK:
            if task_id in _CANCELLED:
                raise InterruptedError("任务已取消")
            _ACTIVE_PROCS[task_id] = slot.proc
        assert slot.conn is not None
        try:
            slot.conn.send(
                {
                    "cmd": "run",
                    "old_path_str": str(old_path),
                    "new_path_str": str(new_path),
                    "task_id": task_id,
                    "old_name": old_name,
                    "new_name": new_name,
                    "heatmap_dir_str": str(heatmap_dir),
                    "document_type": document_type,
                    "llm_cfg": llm_cfg,
                    "llm_enabled": llm_enabled,
                    "out_json_path_str": str(out_json_path),
                    "err_txt_path_str": str(err_txt_path),
                    "progress_json_path_str": str(progress_json_path),
                    "ocr_engine_preference": ocr_engine_pref,
                    "runtime_env": runtime_env,
                    "verification_mode": verification_mode,
                    "document_profile": document_profile,
                }
            )
        except OSError:
            slot.kill_and_reset()
            if _is_cancelled(task_id):
                raise InterruptedError("任务已取消")
            raise

        reply: dict[str, Any] | None = None
        last_db_probe_mono = 0.0
        while True:
            if slot.conn.poll(0.25):
                try:
                    reply = slot.conn.recv()
                except (EOFError, OSError):
                    reply = None
                break
            now_mono = time.monotonic()
            db_cancelled = False
            if db_engine is not None and (now_mono - last_db_probe_mono) >= 0.5:
                last_db_probe_mono = now_mono
                db_cancelled = _is_cancelled_cross_process(db_engine, task_id)
            if _is_cancelled(task_id) or db_cancelled:
                slot.kill_and_reset()
                raise InterruptedError("任务已取消")
            GLOBAL_RESOURCE_GOVERNOR.renew_lease(lease)
            snap = _read_compare_progress_json(progress_json_path)
            if snap is not None:
                tracker.observe(snap, now_mono=now_mono)
            if timeout_sec >= 30:
                hit = tracker.check_timeout(timeout_policy, now_mono=now_mono)
                if hit is not None:
                    _t_kind, t_msg, _t_lim = hit
                    slot.kill_and_reset()
                    raise TimeoutError(f"单文档比对子进程{t_msg}，已强制终止")
            elif (now_mono - started) > timeout_sec:
                slot.kill_and_reset()
                raise TimeoutError(f"单文档比对子进程超时（超过 {timeout_sec} 秒），已强制终止")
            if slot.proc is None or not slot.proc.is_alive():
                if slot.conn is not None and slot.conn.poll(0):
                    try:
                        reply = slot.conn.recv()
                    except (EOFError, OSError):
                        reply = None
                break

        if reply is None:
            exitcode = slot.proc.exitcode if slot.proc is not None else -1
            slot.kill_and_reset()
            if _is_cancelled(task_id):
                raise InterruptedError("任务已取消")
            child_err = ""
            if err_txt_path.is_file():
                try:
                    child_err = err_txt_path.read_text(encoding="utf-8").strip()
                except Exception:
                    child_err = ""
            detail = f"：{child_err}" if child_err else ""
            raise RuntimeError(f"比对隔离子进程异常退出（exitcode={exitcode}）{detail}")

        slot.tasks_completed += 1
        rss_mb = float(reply.get("rss_mb") or 0.0)
        should_recycle = (
            slot.tasks_completed >= max_tasks
            or (rss_limit_mb > 0 and rss_mb >= rss_limit_mb)
        )
        if not reply.get("ok") or not out_json_path.is_file():
            child_err = str(reply.get("error") or "").strip()
            if not child_err and err_txt_path.is_file():
                try:
                    child_err = err_txt_path.read_text(encoding="utf-8").strip()
                except Exception:
                    child_err = ""
            if should_recycle:
                slot.close(graceful=True)
            detail = f"：{child_err}" if child_err else ""
            raise RuntimeError(f"比对隔离子进程执行失败{detail}")

        parsed = json.loads(out_json_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            perf = parsed.get("performance")
            if isinstance(perf, dict):
                perf["queueWaitMs"] = lease.queue_wait_ms
                perf["workerMode"] = "warm_subprocess"
        if should_recycle:
            slot.close(graceful=True)
        return parsed
    except BaseException:
        if slot is not None and not slot.is_alive():
            slot.kill_and_reset()
        raise
    finally:
        with _CANCEL_LOCK:
            _ACTIVE_PROCS.pop(task_id, None)
        for tmp_file in (out_json_path, err_txt_path, progress_json_path):
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass
        if slot is not None:
            _WARM_POOL.release(slot)
        GLOBAL_RESOURCE_GOVERNOR.release(lease)


def _run_compare_isolated(
    *,
    settings: Settings,
    task_id: str,
    old_path: Path,
    new_path: Path,
    old_bytes: bytes,
    new_bytes: bytes,
    old_name: str,
    new_name: str,
    heatmap_dir: Path,
    document_type: str | None,
    llm_cfg: dict[str, Any] | None,
    llm_enabled: bool | None,
    verification_mode: str | None = None,
    document_profile: str | None = None,
    db_engine: Any = None,
) -> dict[str, Any]:
    if not _can_use_compare_subprocess(settings):
        return compare_pdf_bytes(
            old_bytes,
            new_bytes,
            task_id=task_id,
            old_name=old_name,
            new_name=new_name,
            heatmap_dir=heatmap_dir,
            document_type=document_type,
            include_core_checks=True,
            llm_assist_config=llm_cfg,
            llm_enabled=llm_enabled,
            verification_mode=verification_mode,
            document_profile=document_profile,
        )

    if bool(getattr(settings, "compare_worker_reuse", True)):
        return _run_compare_in_warm_worker(
            settings=settings,
            task_id=task_id,
            old_path=old_path,
            new_path=new_path,
            old_name=old_name,
            new_name=new_name,
            heatmap_dir=heatmap_dir,
            document_type=document_type,
            llm_cfg=llm_cfg,
            llm_enabled=llm_enabled,
            verification_mode=verification_mode,
            document_profile=document_profile,
            db_engine=db_engine,
        )

    from app.services.execution_governance import (
        GLOBAL_RESOURCE_GOVERNOR,
        ProgressStallTracker,
        build_timeout_policy_from_settings,
        build_worker_runtime_env,
        terminate_process_tree,
    )

    timeout_sec = max(1, int(getattr(settings, "compare_task_timeout_seconds", 480) or 480))
    timeout_policy = build_timeout_policy_from_settings(settings, task_kind="manual")
    max_slots = _resolve_compare_max_slots(int(getattr(settings, "compare_max_concurrency", 0) or 0))
    runtime_env = build_worker_runtime_env(settings, effective_concurrency=max_slots)
    est_pages = _quick_estimate_pages(old_path, new_path)
    out_json_path = old_path.parent / "_compare_result.tmp.json"
    err_txt_path = old_path.parent / "_compare_error.tmp.txt"
    progress_json_path = old_path.parent / "_compare_progress.tmp.json"
    lease = GLOBAL_RESOURCE_GOVERNOR.acquire(
        task_kind="manual",
        requested_max_slots=max_slots,
        estimated_pages=est_pages,
        large_doc_page_threshold=int(getattr(settings, "compare_large_doc_page_threshold", 60) or 60),
        queue_timeout_seconds=timeout_policy.queue_timeout_seconds,
    )
    mp_ctx = multiprocessing.get_context("spawn")
    proc = mp_ctx.Process(
        target=_compare_pdf_subprocess_entry,
        args=(
            str(old_path),
            str(new_path),
            task_id,
            old_name,
            new_name,
            str(heatmap_dir),
            document_type,
            llm_cfg,
            llm_enabled,
            str(out_json_path),
            str(err_txt_path),
            str(progress_json_path),
            str(getattr(settings, "ocr_engine_preference", "") or "").strip(),
            model_scene.gateway_for_worker(),
            runtime_env,
            verification_mode,
            document_profile,
        ),
        daemon=True,
    )
    with _CANCEL_LOCK:
        if task_id in _CANCELLED:
            GLOBAL_RESOURCE_GOVERNOR.release(lease)
            raise InterruptedError("任务已取消")
        _ACTIVE_PROCS[task_id] = proc
    started = time.monotonic()
    tracker = ProgressStallTracker(started_mono=started)
    tracker.max_pages = est_pages
    try:
        proc.start()
        last_db_probe_mono = 0.0
        while proc.is_alive():
            proc.join(timeout=0.25)
            now_mono = time.monotonic()
            db_cancelled = False
            if db_engine is not None and (now_mono - last_db_probe_mono) >= 0.5:
                last_db_probe_mono = now_mono
                db_cancelled = _is_cancelled_cross_process(db_engine, task_id)
            if _is_cancelled(task_id) or db_cancelled:
                try:
                    terminate_process_tree(getattr(proc, "pid", None), grace_seconds=0.15)
                    proc.kill()
                except Exception:
                    pass
                proc.join(timeout=2.0)
                raise InterruptedError("任务已取消")
            GLOBAL_RESOURCE_GOVERNOR.renew_lease(lease)
            snap = _read_compare_progress_json(progress_json_path)
            if snap is not None:
                tracker.observe(snap, now_mono=now_mono)
            if timeout_sec >= 30:
                hit = tracker.check_timeout(timeout_policy, now_mono=now_mono)
                if hit is not None:
                    _t_kind, t_msg, _t_lim = hit
                    try:
                        terminate_process_tree(getattr(proc, "pid", None), grace_seconds=0.15)
                        proc.kill()
                    except Exception:
                        pass
                    proc.join(timeout=2.0)
                    raise TimeoutError(f"单文档比对子进程{t_msg}，已强制终止")
            elif (now_mono - started) > timeout_sec:
                try:
                    terminate_process_tree(getattr(proc, "pid", None), grace_seconds=0.15)
                    proc.kill()
                except Exception:
                    pass
                proc.join(timeout=2.0)
                raise TimeoutError(f"单文档比对子进程超时（超过 {timeout_sec} 秒），已强制终止")
        if proc.exitcode != 0 or not out_json_path.is_file():
            child_err = ""
            if err_txt_path.is_file():
                try:
                    child_err = err_txt_path.read_text(encoding="utf-8").strip()
                except Exception:
                    child_err = ""
            detail = f"：{child_err}" if child_err else ""
            raise RuntimeError(f"比对隔离子进程异常退出（exitcode={proc.exitcode}）{detail}")
        parsed = json.loads(out_json_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            perf = parsed.get("performance")
            if isinstance(perf, dict):
                perf["queueWaitMs"] = lease.queue_wait_ms
                perf["workerMode"] = "oneshot_subprocess"
        return parsed
    finally:
        with _CANCEL_LOCK:
            _ACTIVE_PROCS.pop(task_id, None)
        for tmp_file in (out_json_path, err_txt_path, progress_json_path):
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass
        GLOBAL_RESOURCE_GOVERNOR.release(lease)


def _build_failed_task_result(
    *,
    task_id: str,
    old_name: str,
    new_name: str,
    old_size: int,
    new_size: int,
    exc: Exception,
) -> tuple[dict[str, Any], str]:
    exc_name = type(exc).__name__
    exc_detail = str(exc).strip()
    err_summary = f"{exc_name}: {exc_detail}" if exc_detail else exc_name
    err_summary = err_summary[:500]
    if isinstance(exc, TimeoutError):
        statement = f"比对过程失败（{exc_detail or '任务执行超时'}）。不能把失败当成两份 PDF 一致。"
    elif exc_detail:
        statement = f"比对过程失败（{exc_detail[:180]}）。不能把失败当成两份 PDF 一致。"
    else:
        statement = "比对过程失败。不能把失败当成两份 PDF 一致。"
    result = {
        "id": task_id,
        "status": "failed",
        "verdict": "无法判定",
        "statement": statement,
        "oldFile": {"name": old_name, "size": old_size, "sha256": "", "pageCount": 0, "pdfVersion": ""},
        "newFile": {"name": new_name, "size": new_size, "sha256": "", "pageCount": 0, "pdfVersion": ""},
        "summary": {
            "oldPageCount": 0,
            "newPageCount": 0,
            "matchedPages": 0,
            "addedPages": 0,
            "missingPages": 0,
            "splitMergeCandidates": 0,
            "diffCount": 0,
            "highRiskCount": 0,
            "reviewCount": 0,
            "coverage": {
                "text": "failed",
                "tables": "failed",
                "vectors": "failed",
                "images": "failed",
                "visual": "failed",
                "ocr": "failed",
                "qr": "failed",
                "notes": [f"引擎异常：{err_summary[:260]}"],
            },
        },
        "pageMatches": [],
        "diffs": [],
        "preflight": {
            "old": {"ok": False, "error": "比对未完成"},
            "new": {"ok": False, "error": "比对未完成"},
        },
        "limitations": [],
        "error": err_summary,
    }
    return result, err_summary


def new_task_id() -> str:
    return f"PC-{secrets.token_hex(4).upper()}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _name(raw: str) -> str:
    name = Path(raw or "").name.strip() or "document.pdf"
    return name[:300]


def _maybe_auto_trigger_document_ai(
    session: Session,
    session_factory: Any,
    settings: Settings,
    *,
    task_id: str,
    is_batch: bool = False,
    org_scope: str = "",
) -> None:
    """Auto-trigger Document AI difficult-page review after a deterministic PDF compare succeeds.

    Strict safety invariants:
    - OFF mode executes ZERO external calls and ZERO extra DB writes.
    - Batch tasks (`is_batch=True`) are blocked unless `DOCUMENT_AI_BATCH_ALLOWED=true`.
    - Exceptions are fully isolated so deterministic comparison results are NEVER impacted.
    - DEF-11: Propagates explicit `org_scope` (orchestrator falls back to strict task-isolated
      namespace when org provenance is absent, never a shared global namespace).
    """
    try:
        from app.services.document_ai import (
            DocumentAIMode,
            get_document_ai_service,
            trigger_task_document_ai,
        )

        svc = get_document_ai_service()
        if svc.config.effective_mode == DocumentAIMode.OFF:
            return
        if not svc.config.auto_trigger_on_pdf_complete:
            return
        trigger_task_document_ai(
            session,
            session_factory,
            task_id=task_id,
            pdf_compare_dir=Path(settings.pdf_compare_dir),
            operator="auto_hook",
            trigger="auto",
            side="both",
            org_scope=str(org_scope or "").strip(),
            is_batch=bool(is_batch),
            async_mode=True,
            service=svc,
        )
    except Exception:
        pass


def run_task(
    session: Session,
    settings: Settings,
    *,
    old_name: str,
    new_name: str,
    old_bytes: bytes,
    new_bytes: bytes,
    document_type: str | None = None,
    llm_enabled: bool | None = None,
    is_batch: bool = False,
    org_scope: str = "",
    operator: str = "",
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> dict:
    if len(old_bytes) > MAX_BYTES or len(new_bytes) > MAX_BYTES:
        raise ApiError(413, "payload_too_large", "单个 PDF 不能超过 40MB")
    if not old_bytes or not new_bytes:
        raise ApiError(400, "validation_error", "基准文档和目标文档都不能为空")
    _check_pdf_page_limit(old_bytes, new_bytes, settings)

    task_id = new_task_id()
    root = Path(settings.pdf_compare_dir)
    folder = root / task_id
    folder.mkdir(parents=True, exist_ok=True)
    old_path = folder / "old.pdf"
    new_path = folder / "new.pdf"
    old_path.write_bytes(old_bytes)
    new_path.write_bytes(new_bytes)

    now = _now()
    row = PdfCompareTaskRow(
        id=task_id,
        created_at=now,
        updated_at=now,
        finished_at=None,
        status="running",
        verdict="无法判定",
        old_file_name=_name(old_name),
        new_file_name=_name(new_name),
        old_size=len(old_bytes),
        new_size=len(new_bytes),
        old_sha256="",
        new_sha256="",
        old_path=str(old_path),
        new_path=str(new_path),
        error_message="",
        result_json=({"requestedOperator": operator.strip()[:200]} if operator and operator.strip() else None),
        reviews_json={},
    )
    session.add(row)
    # Commit before the long compare so SQLite does not hold a write lock
    # for the whole OCR/diff run (that blocks login and other writes).
    from app.services.workbench_settings import get_llm_assist_config

    llm_cfg = get_llm_assist_config(session, settings)
    session.commit()
    old_file_name = row.old_file_name
    new_file_name = row.new_file_name

    try:
        result = _run_compare_isolated(
            settings=settings,
            task_id=task_id,
            old_path=old_path,
            new_path=new_path,
            old_bytes=old_bytes,
            new_bytes=new_bytes,
            old_name=old_file_name,
            new_name=new_file_name,
            heatmap_dir=folder / "heatmaps",
            document_type=document_type,
            llm_cfg=llm_cfg,
            llm_enabled=llm_enabled,
            verification_mode=verification_mode,
            document_profile=document_profile,
        )
        next_status = "succeeded"
        err_msg = ""
    except Exception as exc:
        result, err_msg = _build_failed_task_result(
            task_id=task_id,
            old_name=old_file_name,
            new_name=new_file_name,
            old_size=len(old_bytes),
            new_size=len(new_bytes),
            exc=exc,
        )
        next_status = "failed"

    finished = _now()
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(500, "internal_error", "比对任务记录丢失")
    # Terminal-state idempotency guard: never overwrite already-cancelled/failed/succeeded task
    if row.status in {"cancelled", "failed", "succeeded"} or _is_cancelled(task_id):
        if row.status not in {"cancelled", "failed", "succeeded"}:
            row.status = "cancelled"
            row.verdict = "无法判定"
            row.finished_at = row.finished_at or finished
            row.updated_at = finished
            session.flush()
        _clear_cancelled(task_id)
        return _public(row)
    result["status"] = next_status
    result["createdAt"] = now.isoformat()
    result["finishedAt"] = finished.isoformat()
    result["reviews"] = row.reviews_json or {}
    if org_scope and org_scope.strip():
        result["requestedOrgScope"] = org_scope.strip()
    if operator and operator.strip():
        result["requestedOperator"] = operator.strip()[:200]
    row.status = next_status
    row.error_message = err_msg
    row.finished_at = finished
    row.updated_at = finished
    row.verdict = str(result.get("verdict") or "无法判定")
    row.old_sha256 = str((result.get("oldFile") or {}).get("sha256") or "")
    row.new_sha256 = str((result.get("newFile") or {}).get("sha256") or "")
    row.result_json = result
    try:
        from app.services.ai_observability_store import persist_ai_traces

        ai_obs = result.get("aiObservability") if isinstance(result.get("aiObservability"), dict) else {}
        ai_calls = list(ai_obs.get("calls") or [])
        if not ai_calls and isinstance(result.get("llmAssist"), dict):
            ai_calls = list(result["llmAssist"].get("aiCalls") or [])
        persist_ai_traces(session, ai_calls, task_id=task_id, operator="compare")
    except Exception:
        pass
    session.flush()
    if next_status == "succeeded":
        from sqlalchemy.orm import sessionmaker as _sm

        bind = session.get_bind()
        if bind is not None:
            _maybe_auto_trigger_document_ai(
                session,
                _sm(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False),
                settings,
                task_id=task_id,
                is_batch=is_batch,
                org_scope=org_scope,
            )
    return _public(row)


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _compute_task_duration_ms(row: PdfCompareTaskRow) -> int | None:
    if row.status in {"queued", "running"}:
        return None
    if row.created_at is None or row.finished_at is None:
        return None
    start = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
    end = row.finished_at if row.finished_at.tzinfo else row.finished_at.replace(tzinfo=timezone.utc)
    return max(0, int(round((end - start).total_seconds() * 1000)))


def _public(row: PdfCompareTaskRow) -> dict:
    payload = dict(row.result_json or {})
    payload["id"] = row.id
    payload["status"] = row.status
    payload["verdict"] = row.verdict or payload.get("verdict") or "无法判定"
    payload["createdAt"] = _iso_utc(row.created_at)
    payload["finishedAt"] = _iso_utc(row.finished_at)
    payload["durationMs"] = _compute_task_duration_ms(row)
    reviews = row.reviews_json or {}
    payload["reviews"] = reviews
    if isinstance(payload.get("aiObservability"), dict):
        obs = dict(payload["aiObservability"])
        base_timeline = list(obs.get("timeline") or [])
        manual_entries = []
        for diff_id, rev in reviews.items():
            if not isinstance(rev, dict):
                continue
            r_status = str(rev.get("status") or "unreviewed")
            if r_status == "unreviewed":
                continue
            status_label = "人工确认差异有效" if r_status == "confirmed" else "人工判定忽略/误报"
            manual_entries.append(
                {
                    "id": f"tl-manual-{diff_id}-{rev.get('updatedAt') or ''}",
                    "timestamp": str(rev.get("updatedAt") or ""),
                    "stage": "manual_review",
                    "stageLabel": "人工复核确认",
                    "role": "manual_confirmation",
                    "engine": "human_reviewer",
                    "verdict": r_status.upper(),
                    "summary": f"{diff_id}：{status_label}" + (f"（{rev.get('note')}）" if rev.get("note") else ""),
                    "adopted": True,
                    "adoptionReason": f"人工复核状态更新为 {r_status}",
                    "traceId": "",
                    "diffId": diff_id,
                }
            )
        if manual_entries:
            manual_entries.sort(key=lambda item: str(item.get("timestamp") or ""))
            obs["timeline"] = base_timeline + manual_entries
        payload["aiObservability"] = obs
    if row.error_message and not payload.get("error"):
        payload["error"] = row.error_message
    if row.status in {"queued", "running"} and row.old_path:
        progress_file = Path(row.old_path).parent / "_compare_progress.tmp.json"
        if progress_file.is_file():
            try:
                prog = json.loads(progress_file.read_text(encoding="utf-8"))
                if isinstance(prog, dict) and prog.get("message"):
                    payload["progress"] = prog
                    payload["statement"] = str(prog["message"])
            except Exception:
                pass
        if "progress" not in payload:
            created_iso = row.created_at.isoformat()
            q_msg = (
                "比对任务已进入后台队列，等待工作进程分配..."
                if row.status == "queued"
                else "正在拉起隔离子进程并初始化比对引擎..."
            )
            q_stage = "queued" if row.status == "queued" else "starting_engine"
            payload["progress"] = {
                "stage": q_stage,
                "label": _PROGRESS_STAGE_LABELS.get(q_stage, q_stage),
                "message": q_msg,
                "percent": 1 if row.status == "running" else 0,
                "startedAt": created_iso,
                "updatedAt": _now().isoformat(),
                "steps": [
                    {
                        "stage": q_stage,
                        "label": _PROGRESS_STAGE_LABELS.get(q_stage, q_stage),
                        "status": "running",
                        "message": q_msg,
                        "percent": 1 if row.status == "running" else 0,
                        "startedAt": created_iso,
                        "updatedAt": _now().isoformat(),
                        "finishedAt": None,
                        "elapsedMs": 0,
                        "updates": [q_msg],
                    }
                ],
            }
    return payload


def _summary(row: PdfCompareTaskRow) -> dict:
    result = row.result_json or {}
    summary = result.get("summary") or {}
    return {
        "id": row.id,
        "status": row.status,
        "verdict": row.verdict,
        "createdAt": _iso_utc(row.created_at),
        "finishedAt": _iso_utc(row.finished_at),
        "durationMs": _compute_task_duration_ms(row),
        "oldFileName": row.old_file_name,
        "newFileName": row.new_file_name,
        "diffCount": summary.get("diffCount") or 0,
        "highRiskCount": summary.get("highRiskCount") or 0,
        "reviewCount": summary.get("reviewCount") or 0,
        "verificationMode": result.get("verificationMode") or result.get("requestedVerificationMode") or "tolerant",
        "documentProfile": result.get("documentProfile") or result.get("requestedDocumentProfile") or "none",
    }


def get_task(session: Session, task_id: str) -> dict | None:
    if not TASK_ID.match(task_id):
        raise ApiError(400, "validation_error", "任务编号格式不正确")
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        return None
    return _public(row)


def get_heatmap_file(session: Session, settings: Settings, task_id: str, name: str) -> Path:
    if not TASK_ID.match(task_id):
        raise ApiError(400, "validation_error", "任务编号格式不正确")
    safe = Path(name).name
    if not safe.endswith(".png") or ".." in name:
        raise ApiError(400, "validation_error", "热力图文件名不正确")
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", "未找到比对任务")
    path = Path(settings.pdf_compare_dir) / task_id / "heatmaps" / safe
    if not path.is_file():
        raise ApiError(404, "not_found", "未找到热力图")
    return path


def list_tasks(session: Session, limit: int = 20) -> list[dict]:
    rows = session.scalars(
        select(PdfCompareTaskRow).order_by(PdfCompareTaskRow.created_at.desc()).limit(limit)
    ).all()
    return [_summary(row) for row in rows]


def set_review(session: Session, task_id: str, diff_id: str, status: str, note: str) -> dict:
    if not TASK_ID.match(task_id):
        raise ApiError(400, "validation_error", "任务编号格式不正确")
    if status not in REVIEW_STATUSES:
        raise ApiError(400, "validation_error", "复核状态只能是 unreviewed、confirmed 或 rejected")
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", "未找到比对任务")
    diffs = (row.result_json or {}).get("diffs") or []
    if not any(item.get("id") == diff_id for item in diffs):
        raise ApiError(404, "not_found", "未找到差异条目")
    reviews = dict(row.reviews_json or {})
    reviews[diff_id] = {
        "status": status,
        "note": (note or "")[:500],
        "updatedAt": _now().isoformat(),
    }
    row.reviews_json = reviews
    row.updated_at = _now()
    session.flush()
    return _public(row)


def _is_cancelled(task_id: str) -> bool:
    from app.services.compare_platform.cancellation import TASK_CANCELLATION_REGISTRY

    with _CANCEL_LOCK:
        if task_id in _CANCELLED:
            return True
    return TASK_CANCELLATION_REGISTRY.is_cancelled(task_id)


def _clear_cancelled(task_id: str) -> None:
    from app.services.compare_platform.cancellation import TASK_CANCELLATION_REGISTRY

    with _CANCEL_LOCK:
        _CANCELLED.discard(task_id)
        _QUEUED_FUTURES.pop(task_id, None)
    TASK_CANCELLATION_REGISTRY.cleanup(task_id)


def _cleanup_task_temp_files(folder: Path | None) -> int:
    if folder is None or not folder.is_dir() or not TASK_ID.match(folder.name):
        return 0
    cleaned = 0
    for name in ("_compare_result.tmp.json", "_compare_error.tmp.txt", "_compare_progress.tmp.json"):
        p = folder / name
        try:
            if p.is_file():
                p.unlink(missing_ok=True)
                cleaned += 1
        except Exception:
            pass
    for p in folder.glob("._compare_progress.tmp.json.*.tmp"):
        try:
            if p.is_file():
                p.unlink(missing_ok=True)
                cleaned += 1
        except Exception:
            pass
    return cleaned


def _execute_queued_task(engine: Any, settings: Settings, task_id: str) -> None:
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    folder = Path(settings.pdf_compare_dir) / task_id
    with factory() as session:
        row = session.get(PdfCompareTaskRow, task_id)
        if row is None or row.status == "cancelled" or _is_cancelled(task_id):
            _clear_cancelled(task_id)
            return
        row.status = "running"
        row.updated_at = _now()
        session.commit()

        old_path = Path(row.old_path)
        new_path = Path(row.new_path)
        old_bytes = old_path.read_bytes()
        new_bytes = new_path.read_bytes()
        old_name = row.old_file_name
        new_name = row.new_file_name
        queued_doc_type = (row.result_json or {}).get("requestedDocumentType")
        queued_llm_enabled = (row.result_json or {}).get("requestedLlmEnabled")
        queued_is_batch = bool((row.result_json or {}).get("requestedIsBatch", False))
        queued_verification_mode = (row.result_json or {}).get("requestedVerificationMode")
        queued_document_profile = (row.result_json or {}).get("requestedDocumentProfile")
        from app.services.workbench_settings import get_llm_assist_config

        llm_cfg = get_llm_assist_config(session, settings)

    if _is_cancelled(task_id):
        with factory() as session:
            row = session.get(PdfCompareTaskRow, task_id)
            if row is not None and row.status != "cancelled":
                row.status = "cancelled"
                row.verdict = "无法判定"
                row.finished_at = _now()
                row.updated_at = _now()
                session.commit()
        _clear_cancelled(task_id)
        return

    try:
        result = _run_compare_isolated(
            settings=settings,
            task_id=task_id,
            old_path=old_path,
            new_path=new_path,
            old_bytes=old_bytes,
            new_bytes=new_bytes,
            old_name=old_name,
            new_name=new_name,
            heatmap_dir=folder / "heatmaps",
            document_type=queued_doc_type,
            llm_cfg=llm_cfg,
            llm_enabled=queued_llm_enabled,
            verification_mode=queued_verification_mode,
            document_profile=queued_document_profile,
            db_engine=engine,
        )
        next_status = "succeeded"
        err_msg = ""
    except Exception as exc:
        result, err_msg = _build_failed_task_result(
            task_id=task_id,
            old_name=old_name,
            new_name=new_name,
            old_size=len(old_bytes),
            new_size=len(new_bytes),
            exc=exc,
        )
        next_status = "failed"

    finished = _now()
    with factory() as session:
        row = session.get(PdfCompareTaskRow, task_id)
        if row is None:
            _clear_cancelled(task_id)
            return
        # Terminal-state idempotency guard: late worker results MUST NOT overwrite cancelled/failed/succeeded rows
        if row.status in {"cancelled", "failed", "succeeded"} or _is_cancelled(task_id):
            if row.status == "cancelled" or _is_cancelled(task_id):
                row.status = "cancelled"
                row.verdict = "无法判定"
                row.finished_at = row.finished_at or finished
                row.updated_at = finished
                payload = dict(row.result_json or {})
                payload["status"] = "cancelled"
                payload["verdict"] = "无法判定"
                payload["statement"] = "任务已取消，不能把未完成的比对当成一致。"
                row.result_json = payload
                session.commit()
            _clear_cancelled(task_id)
            return
        result["status"] = next_status
        result["createdAt"] = row.created_at.isoformat()
        result["finishedAt"] = finished.isoformat()
        result["reviews"] = row.reviews_json or {}
        queued_org_scope = str((row.result_json or {}).get("requestedOrgScope") or "").strip() if isinstance(row.result_json, dict) else ""
        if queued_org_scope:
            result["requestedOrgScope"] = queued_org_scope
        queued_operator = str((row.result_json or {}).get("requestedOperator") or "").strip() if isinstance(row.result_json, dict) else ""
        if queued_operator:
            result["requestedOperator"] = queued_operator
        row.status = next_status
        row.error_message = err_msg
        row.finished_at = finished
        row.updated_at = finished
        row.verdict = str(result.get("verdict") or "无法判定")
        row.old_sha256 = str((result.get("oldFile") or {}).get("sha256") or "")
        row.new_sha256 = str((result.get("newFile") or {}).get("sha256") or "")
        row.result_json = result
        try:
            from app.services.ai_observability_store import persist_ai_traces

            ai_obs = result.get("aiObservability") if isinstance(result.get("aiObservability"), dict) else {}
            ai_calls = list(ai_obs.get("calls") or [])
            if not ai_calls and isinstance(result.get("llmAssist"), dict):
                ai_calls = list(result["llmAssist"].get("aiCalls") or [])
            persist_ai_traces(session, ai_calls, task_id=task_id, operator="compare")
        except Exception:
            pass
        session.commit()
        if next_status == "succeeded":
            _maybe_auto_trigger_document_ai(
                session,
                factory,
                settings,
                task_id=task_id,
                is_batch=queued_is_batch,
                org_scope=queued_org_scope,
            )
    _clear_cancelled(task_id)


def enqueue_task(
    session: Session,
    engine: Any,
    settings: Settings,
    *,
    old_name: str,
    new_name: str,
    old_bytes: bytes,
    new_bytes: bytes,
    document_type: str | None = None,
    llm_enabled: bool | None = None,
    is_batch: bool = False,
    org_scope: str = "",
    operator: str = "",
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> dict:
    if len(old_bytes) > MAX_BYTES or len(new_bytes) > MAX_BYTES:
        raise ApiError(413, "payload_too_large", "单个 PDF 不能超过 40MB")
    if not old_bytes or not new_bytes:
        raise ApiError(400, "validation_error", "基准文档和目标文档都不能为空")
    _check_pdf_page_limit(old_bytes, new_bytes, settings)

    task_id = new_task_id()
    root = Path(settings.pdf_compare_dir)
    folder = root / task_id
    folder.mkdir(parents=True, exist_ok=True)
    old_path = folder / "old.pdf"
    new_path = folder / "new.pdf"
    old_path.write_bytes(old_bytes)
    new_path.write_bytes(new_bytes)

    now = _now()
    safe_old = _name(old_name)
    safe_new = _name(new_name)
    queued_payload = {
        "id": task_id,
        "status": "queued",
        "requestedDocumentType": document_type,
        "requestedLlmEnabled": llm_enabled,
        "requestedIsBatch": bool(is_batch),
        "requestedVerificationMode": verification_mode,
        "requestedDocumentProfile": document_profile,
        "verificationMode": "strict" if str(verification_mode or "").strip().lower() == "strict" else "tolerant",
        "documentProfile": (document_profile or "none"),
        **({"requestedOrgScope": org_scope.strip()} if org_scope and org_scope.strip() else {}),
        **({"requestedOperator": operator.strip()[:200]} if operator and operator.strip() else {}),
        "verdict": "无法判定",
        "statement": "比对任务排队执行中...",
        "oldFile": {"name": safe_old, "size": len(old_bytes), "sha256": "", "pageCount": 0, "pdfVersion": ""},
        "newFile": {"name": safe_new, "size": len(new_bytes), "sha256": "", "pageCount": 0, "pdfVersion": ""},
        "summary": {
            "oldPageCount": 0,
            "newPageCount": 0,
            "matchedPages": 0,
            "addedPages": 0,
            "missingPages": 0,
            "splitMergeCandidates": 0,
            "diffCount": 0,
            "highRiskCount": 0,
            "reviewCount": 0,
            "coverage": {
                "text": "pending",
                "tables": "pending",
                "vectors": "pending",
                "images": "pending",
                "visual": "pending",
                "ocr": "pending",
                "qr": "pending",
                "notes": [],
            },
        },
        "pageMatches": [],
        "diffs": [],
        "limitations": [],
        "error": "",
    }
    row = PdfCompareTaskRow(
        id=task_id,
        created_at=now,
        updated_at=now,
        finished_at=None,
        status="queued",
        verdict="无法判定",
        old_file_name=safe_old,
        new_file_name=safe_new,
        old_size=len(old_bytes),
        new_size=len(new_bytes),
        old_sha256="",
        new_sha256="",
        old_path=str(old_path),
        new_path=str(new_path),
        error_message="",
        result_json=queued_payload,
        reviews_json={},
    )
    session.add(row)
    session.commit()
    from app.services.compare_platform.cancellation import TASK_CANCELLATION_REGISTRY

    TASK_CANCELLATION_REGISTRY.register(task_id)
    fut = _EXECUTOR.submit(_execute_queued_task, engine, settings, task_id)
    with _CANCEL_LOCK:
        _QUEUED_FUTURES[task_id] = fut
    TASK_CANCELLATION_REGISTRY.attach_future(task_id, fut)
    return _public(row)


def recover_interrupted_compare_tasks(session: Session) -> int:
    """Mark pdf_compare_tasks left in queued/running across process restarts as failed."""
    rows = list(
        session.scalars(
            select(PdfCompareTaskRow).where(PdfCompareTaskRow.status.in_(("queued", "running")))
        ).all()
    )
    if not rows:
        return 0
    now = _now()
    for row in rows:
        row.status = "failed"
        row.verdict = "无法判定"
        row.error_message = row.error_message or "服务重启时任务尚未完成，已标为中断失败"
        row.finished_at = row.finished_at or now
        row.updated_at = now
        payload = dict(row.result_json or {})
        payload["status"] = "failed"
        payload["verdict"] = "无法判定"
        payload["statement"] = "服务重启导致比对任务中断，不能把未完成的比对当成一致。"
        payload["error"] = row.error_message
        row.result_json = payload
    session.commit()
    return len(rows)


def get_task_owner(session: Session, task_id: str) -> str:
    """Return authoritative creator/operator recorded for a PDF compare task (empty string for legacy rows)."""
    if not TASK_ID.match(task_id):
        return ""
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        return ""
    if isinstance(row.result_json, dict):
        owner = str(row.result_json.get("requestedOperator") or "").strip()
        if owner:
            return owner
    from app.models.compare import CompareTaskRow

    linked = session.execute(
        select(CompareTaskRow.created_by)
        .where(CompareTaskRow.source_table == "pdf_compare_tasks")
        .where(CompareTaskRow.source_task_id == task_id)
    ).scalar_one_or_none()
    return str(linked or "").strip()


def cancel_task_with_detail(
    session: Session,
    task_id: str,
    *,
    operator: str = "",
    reason: str = "user_requested",
) -> tuple[dict, dict[str, Any]]:
    """Cancel a PDF compare task cooperatively/preemptively, propagate to Document AI, and sync unified metadata."""
    if not TASK_ID.match(task_id):
        raise ApiError(400, "validation_error", "任务编号格式不正确")
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", "未找到比对任务")

    from app.models.compare import CompareTaskRow
    from app.services.compare_platform.cancellation import TASK_CANCELLATION_REGISTRY

    prev_status = str(row.status or "").strip().lower()
    now = _now()

    # Always signal local registries, revoke queued future, and kill active subprocess tree
    reg_detail = TASK_CANCELLATION_REGISTRY.request_cancel(task_id, reason=reason, operator=operator)
    revoked_before_start = bool(reg_detail.get("revokedBeforeStart", False))
    subprocess_terminated = bool(reg_detail.get("subprocessTerminated", False))

    with _CANCEL_LOCK:
        _CANCELLED.add(task_id)
        active_proc = _ACTIVE_PROCS.get(task_id)
        queued_fut = _QUEUED_FUTURES.pop(task_id, None)

    if queued_fut is not None and not revoked_before_start:
        try:
            revoked_before_start = bool(queued_fut.cancel())
        except Exception:
            pass

    if active_proc is not None and active_proc.is_alive():
        from app.services.execution_governance import terminate_process_tree

        try:
            terminate_process_tree(getattr(active_proc, "pid", None), grace_seconds=0.15)
            active_proc.kill()
            subprocess_terminated = True
        except Exception:
            pass

    # Propagate cancellation to any active companion Document AI job (best-effort)
    doc_ai_cancel: dict[str, Any] = {"cancelled": False, "status": "not_active"}
    try:
        from app.services.document_ai.orchestrator import cancel_task_document_ai

        doc_ai_cancel = cancel_task_document_ai(session, task_id=task_id)
    except Exception:
        doc_ai_cancel = {"cancelled": False, "status": "propagation_skipped"}

    temp_cleaned = _cleanup_task_temp_files(Path(row.old_path).parent if row.old_path else None)

    outcome: str
    if prev_status in {"queued", "running"}:
        row.status = "cancelled"
        row.verdict = "无法判定"
        row.cancel_requested_at = row.cancel_requested_at or now
        row.finished_at = now
        row.updated_at = now
        payload = dict(row.result_json or {})
        payload["status"] = "cancelled"
        payload["verdict"] = "无法判定"
        payload["statement"] = "任务已取消，不能把未完成的比对当成一致。"
        payload["cancelInfo"] = {
            "cancelledAt": _iso_utc(now),
            "cancelledBy": operator or "",
            "reason": reason or "user_requested",
            "previousStatus": prev_status,
            "revokedBeforeStart": revoked_before_start,
            "subprocessTerminated": subprocess_terminated,
            "tempFilesCleaned": temp_cleaned,
            "documentAiCancel": doc_ai_cancel,
        }
        row.result_json = payload
        # Keep any linked unified compare_tasks row strictly consistent
        linked_rows = list(
            session.scalars(
                select(CompareTaskRow)
                .where(CompareTaskRow.source_table == "pdf_compare_tasks")
                .where(CompareTaskRow.source_task_id == task_id)
            ).all()
        )
        for linked in linked_rows:
            if str(linked.status or "").lower() in {"queued", "running"}:
                linked.status = "cancelled"
                linked.verdict = "INCOMPLETE"
                linked.finished_at = now
                linked.updated_at = now
                linked.error_message = "任务已由操作人主动停止"
        session.flush()
        outcome = "cancelled_immediately" if prev_status == "queued" else "cancelled_running"
    elif prev_status == "cancelled":
        outcome = "already_cancelled"
    else:
        outcome = "already_terminal"

    external_note = (
        "伴随的远端 Document AI 推理请求正在模型机执行中，已标记取消并隔离迟到结果，避免远端叠加推理"
        if doc_ai_cancel.get("status") == "CANCEL_REQUESTED"
        else None
    )
    cancel_state = (
        "remote_still_running"
        if doc_ai_cancel.get("status") == "CANCEL_REQUESTED"
        else (
            "already_completed"
            if outcome == "already_terminal"
            else ("stopped" if (outcome in {"cancelled_immediately", "already_cancelled"} or subprocess_terminated) else "cancel_requested")
        )
    )
    cancel_detail: dict[str, Any] = {
        "taskId": task_id,
        "outcome": outcome,
        "cancelState": cancel_state,
        "crossProcessSignalPersisted": True,
        "previousStatus": prev_status,
        "status": row.status,
        "revokedBeforeStart": revoked_before_start,
        "subprocessTerminated": subprocess_terminated,
        "tempFilesCleaned": temp_cleaned,
        "documentAiCancel": doc_ai_cancel,
        **({"externalCancelNote": external_note} if external_note else {}),
    }
    return _public(row), cancel_detail


def cancel_task(session: Session, task_id: str) -> dict:
    task, _detail = cancel_task_with_detail(session, task_id)
    return task
