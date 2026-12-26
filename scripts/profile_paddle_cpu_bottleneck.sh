#!/usr/bin/env bash
# ==============================================================================
# Read-Only PaddleOCR-VL-1.8 / PP-OCRv5 System & Thread-Level Diagnostic Script
# Target Host: Kylin V10 Linux x86_64 (e.g., 10.154.0.54, /app/paddleocr-vl)
#
# DIAGNOSTIC SCOPE BOUNDARY (STRICTLY ENFORCED):
# - Layer 1 (System-Level Resource Diagnostics): CPU ISA, memory, Swap, actual
#   per-PID cgroup v1/v2 memory/cpu/cpuset limits & failcnt, loaded BLAS/OneDNN libs.
# - Layer 2 (Process/Thread-Level Sampling): accurate Paddle serving PID,
#   cumulative CPU% (ps -L), instantaneous interval CPU% (/proc/<pid>/task/*/stat
#   jiffies delta over --samples N --interval S), and per-thread CPU affinity.
# - NOT Layer 3 (Operator-Level Profiling): outputs from /proc, ps, ldd/maps
#   MUST NOT be cited as operator-level bottleneck attribution. See Section [6]
#   and docs/PADDLE_CPU_BOTTLENECK_RESEARCH.md for offline Kylin V10 Layer 3
#   operator profiling procedures.
#
# STRICT SAFETY INVARIANTS:
# - 100% READ-ONLY: NEVER modifies model files, site-packages, systemd units,
#   generation_config.json, cgroup settings, or running service state.
# - ZERO CREDENTIAL LEAKAGE: strict env var allowlist + secret pattern deny filter.
#
# Usage:
#   bash scripts/profile_paddle_cpu_bottleneck.sh [OUT_FILE]
#   bash scripts/profile_paddle_cpu_bottleneck.sh --samples 12 --interval 5 --out /tmp/diag.txt
#   bash scripts/profile_paddle_cpu_bottleneck.sh --pid 12345 --port 8080 --samples 6 --interval 5
# ==============================================================================
set -euo pipefail
umask 077

PADDLE_DIR="${PADDLE_DIR:-/app/paddleocr-vl}"
PADDLE_PORT="${PADDLE_PORT:-8080}"
TARGET_PID="${PADDLE_PID:-}"
SAMPLES="${SAMPLES:-1}"
INTERVAL="${INTERVAL:-5}"
OUT_FILE=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --pid)
      TARGET_PID="${2:-}"
      shift 2
      ;;
    --port)
      PADDLE_PORT="${2:-8080}"
      shift 2
      ;;
    --paddle-dir)
      PADDLE_DIR="${2:-/app/paddleocr-vl}"
      shift 2
      ;;
    --samples)
      SAMPLES="${2:-1}"
      shift 2
      ;;
    --interval)
      INTERVAL="${2:-5}"
      shift 2
      ;;
    --out)
      OUT_FILE="${2:-}"
      shift 2
      ;;
    -h|--help)
      sed -n '1,35p' "$0"
      exit 0
      ;;
    *)
      if [ -z "${OUT_FILE}" ]; then
        OUT_FILE="$1"
      else
        echo "未知参数：$1" >&2
        exit 2
      fi
      shift
      ;;
  esac
done

if [ -z "${OUT_FILE}" ]; then
  OUT_FILE="/tmp/paddle_cpu_bottleneck_diag_$(date +%Y%m%d_%H%M%S).txt"
fi

if ! [[ "${SAMPLES}" =~ ^[0-9]+$ ]] || [ "${SAMPLES}" -lt 1 ]; then
  echo "错误：--samples 必须为正整数（当前：${SAMPLES}）" >&2
  exit 2
fi
if ! [[ "${INTERVAL}" =~ ^[0-9]+$ ]] || [ "${INTERVAL}" -lt 1 ]; then
  echo "错误：--interval 必须为正整数秒（当前：${INTERVAL}）" >&2
  exit 2
fi

SELF_PID="$$"
PARENT_PID="${PPID:-0}"

discover_paddle_pids() {
  if [ -n "${TARGET_PID}" ]; then
    if [ -d "/proc/${TARGET_PID}" ]; then
      echo "${TARGET_PID}"
      return 0
    fi
    echo ""
    return 0
  fi

  local found=""
  # Priority 1: actual TCP listener bound to PADDLE_PORT (e.g., 127.0.0.1:8080)
  if command -v ss >/dev/null 2>&1; then
    local port_pids
    port_pids="$(ss -ltnp "sport = :${PADDLE_PORT}" 2>/dev/null \
      | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -u || true)"
    for p in ${port_pids}; do
      [ "${p}" = "${SELF_PID}" ] && continue
      [ "${p}" = "${PARENT_PID}" ] && continue
      if [ -r "/proc/${p}/cmdline" ]; then
        found="${found} ${p}"
      fi
    done
  fi

  # Priority 2: cmdline match for Paddle/PaddleX serving workers (excluding self/parent/diag script)
  if [ -z "${found}" ]; then
    local cand_pids
    cand_pids="$(pgrep -f 'paddlex|paddleocr|layout-parsing' 2>/dev/null || true)"
    for p in ${cand_pids}; do
      [ "${p}" = "${SELF_PID}" ] && continue
      [ "${p}" = "${PARENT_PID}" ] && continue
      local cmd
      cmd="$(tr '\0' ' ' < "/proc/${p}/cmdline" 2>/dev/null || true)"
      case "${cmd}" in
        *profile_paddle_cpu_bottleneck*|*pgrep*|*grep*|*awk*) continue ;;
        *python*|*paddlex*|*paddleocr*|*uvicorn*|*gunicorn*) found="${found} ${p}" ;;
      esac
    done
  fi

  echo "${found}" | tr ' ' '\n' | grep -E '^[0-9]+$' | sort -u | tr '\n' ' ' | sed 's/[[:space:]]*$//'
}

inspect_pid_cgroup() {
  local pid="$1"
  local cg_file="/proc/${pid}/cgroup"
  if [ ! -r "${cg_file}" ]; then
    echo "  [WARN] /proc/${pid}/cgroup 不可读"
    return 0
  fi

  echo "  Raw /proc/${pid}/cgroup:"
  sed 's/^/    /' "${cg_file}"

  # Detect systemd unit if present
  local unit_name
  unit_name="$(grep -oE '[A-Za-z0-9_.@-]+\.service' "${cg_file}" | head -n 1 || true)"
  if [ -n "${unit_name}" ] && command -v systemctl >/dev/null 2>&1; then
    echo "  Detected systemd unit: ${unit_name}"
    systemctl show "${unit_name}" \
      -p ActiveState -p MainPID -p CPUQuotaPerSecUSec -p AllowedCPUs \
      -p MemoryMax -p MemoryLimit -p MemorySwapMax -p TasksMax 2>/dev/null \
      | sed 's/^/    /' || true
  fi

  # Parse actual per-PID cgroup v1 & v2 paths (NEVER assume root cgroup!)
  local mem_rel="" cpu_rel="" cpuset_rel="" v2_rel=""
  while IFS=: read -r _hid ctrls rel; do
    case ",${ctrls}," in
      *,memory,*) mem_rel="${rel}" ;;
    esac
    case ",${ctrls}," in
      *,cpu,*|*,cpu,cpuacct,*|*,cpuacct,cpu,*) cpu_rel="${rel}" ;;
    esac
    case ",${ctrls}," in
      *,cpuset,*) cpuset_rel="${rel}" ;;
    esac
    if [ -z "${ctrls}" ]; then
      v2_rel="${rel}"
    fi
  done < "${cg_file}"

  if [ -n "${mem_rel}" ]; then
    local mdir="/sys/fs/cgroup/memory${mem_rel}"
    echo "  Actual cgroup v1 memory path: ${mdir}"
    for f in memory.limit_in_bytes memory.usage_in_bytes memory.max_usage_in_bytes memory.failcnt memory.memsw.limit_in_bytes; do
      if [ -r "${mdir}/${f}" ]; then
        echo "    ${f} = $(tr '\n' ' ' < "${mdir}/${f}")"
      fi
    done
  fi

  if [ -n "${cpu_rel}" ]; then
    local cdir=""
    for base in /sys/fs/cgroup/cpu /sys/fs/cgroup/cpu,cpuacct /sys/fs/cgroup/cpuacct,cpu; do
      if [ -d "${base}${cpu_rel}" ]; then
        cdir="${base}${cpu_rel}"
        break
      fi
    done
    if [ -n "${cdir}" ]; then
      echo "  Actual cgroup v1 cpu path: ${cdir}"
      local quota="" period=""
      [ -r "${cdir}/cpu.cfs_quota_us" ] && quota="$(cat "${cdir}/cpu.cfs_quota_us")"
      [ -r "${cdir}/cpu.cfs_period_us" ] && period="$(cat "${cdir}/cpu.cfs_period_us")"
      echo "    cpu.cfs_quota_us = ${quota:-N/A}"
      echo "    cpu.cfs_period_us = ${period:-N/A}"
      if [[ "${quota}" =~ ^[0-9]+$ ]] && [[ "${period}" =~ ^[0-9]+$ ]] && [ "${period}" -gt 0 ]; then
        awk -v q="${quota}" -v p="${period}" 'BEGIN { printf "    effective_cpu_quota_cores = %.2f (%.0f%%)\n", q/p, (q/p)*100.0 }'
      fi
      [ -r "${cdir}/cpu.stat" ] && sed 's/^/    cpu.stat: /' "${cdir}/cpu.stat"
    fi
  fi

  if [ -n "${cpuset_rel}" ]; then
    local sdir="/sys/fs/cgroup/cpuset${cpuset_rel}"
    echo "  Actual cgroup v1 cpuset path: ${sdir}"
    for f in cpuset.cpus cpuset.mems; do
      [ -r "${sdir}/${f}" ] && echo "    ${f} = $(tr '\n' ' ' < "${sdir}/${f}")"
    done
  fi

  if [ -n "${v2_rel}" ] && [ -d "/sys/fs/cgroup${v2_rel}" ]; then
    local v2dir="/sys/fs/cgroup${v2_rel}"
    echo "  Actual cgroup v2 unified path: ${v2dir}"
    for f in memory.max memory.current memory.peak memory.swap.max cpu.max cpuset.cpus cpuset.cpus.effective; do
      [ -r "${v2dir}/${f}" ] && echo "    ${f} = $(tr '\n' ' ' < "${v2dir}/${f}")"
    done
    [ -r "${v2dir}/cpu.stat" ] && sed 's/^/    cpu.stat: /' "${v2dir}/cpu.stat"
    [ -r "${v2dir}/memory.events" ] && sed 's/^/    memory.events: /' "${v2dir}/memory.events"
  fi
}

select_python_bin() {
  local main_pid="$1"
  local cand=""
  # Priority 1: /app/paddleocr-vl/current/.venv/bin/python (actual Kylin V10 deployment layout)
  for cand in \
    "${PADDLE_DIR}/current/.venv/bin/python" \
    "${PADDLE_DIR}/.venv/bin/python" \
    "${PADDLE_DIR}/venv/bin/python"; do
    if [ -n "${cand}" ] && [ -x "${cand}" ]; then
      echo "${cand}"
      return 0
    fi
  done
  # Priority 2: detected Paddle serving PID executable if it is Python
  if [ -n "${main_pid}" ] && [ -r "/proc/${main_pid}/exe" ]; then
    local exe_path
    exe_path="$(readlink -f "/proc/${main_pid}/exe" 2>/dev/null || true)"
    case "${exe_path}" in
      *python*)
        if [ -x "${exe_path}" ]; then
          echo "${exe_path}"
          return 0
        fi
        ;;
    esac
  fi
  # Priority 3: system python3 fallback
  command -v python3 2>/dev/null || true
}

PIDS="$(discover_paddle_pids)"
MAIN_PID="$(echo "${PIDS}" | awk '{print $1}')"
PY_BIN="$(select_python_bin "${MAIN_PID}")"

{
  echo "========================================================================"
  echo "IntelliDiff -> Paddle Read-Only System & Thread-Level Diagnostics"
  echo "Diagnostic Scope: Layer 1 (System Resources) + Layer 2 (Process/Thread Sampling)"
  echo "IMPORTANT: This output is NOT Layer 3 operator-level profiling!"
  echo "Captured At (UTC): $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "Hostname: $(hostname)"
  echo "PADDLE_DIR: ${PADDLE_DIR} | PADDLE_PORT: ${PADDLE_PORT}"
  echo "Sampling Plan: samples=${SAMPLES}, interval=${INTERVAL}s"
  echo "========================================================================"

  echo ""
  echo "--- [1] Layer 1: OS, Kernel & CPU ISA Flags (AVX2 / AVX-512 / AMX / VNNI) ---"
  uname -a || true
  cat /etc/os-release 2>/dev/null || true
  lscpu 2>/dev/null || true
  echo -n "Detected SIMD/Vector ISA Flags: "
  grep -m1 -oE 'avx512[a-z0-9_]*|avx2|avx|fma|amx_[a-z0-9_]*|vnni' /proc/cpuinfo 2>/dev/null | sort -u | tr '\n' ' '; echo ""

  echo ""
  echo "--- [2] Layer 1: Host Memory & Swap ---"
  free -h || true
  grep -E '^(MemTotal|MemFree|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo 2>/dev/null || true

  echo ""
  echo "--- [3] Layer 1 & 2: Running Paddle Serving PID, Actual Cgroup, Affinity & Safe Env ---"
  if [ -n "${PIDS}" ]; then
    echo "Matched Paddle Serving PIDs: ${PIDS}"
    for pid in ${PIDS}; do
      echo ""
      echo ">> PID=${pid}"
      echo -n "  Cmdline: "
      tr '\0' ' ' < "/proc/${pid}/cmdline" 2>/dev/null | sed -E 's/(--?(token|password|secret|api-key)[= ][^ ]+)/\1=[REDACTED]/Ig'; echo ""
      echo -n "  Executable: "
      readlink -f "/proc/${pid}/exe" 2>/dev/null || echo "N/A"
      echo "  Process CPU Affinity (taskset):"
      taskset -pc "${pid}" 2>/dev/null | sed 's/^/    /' || true
      echo "  Process Memory & Thread Summary:"
      grep -E '^(VmRSS|VmHWM|VmSwap|Threads|Cpus_allowed_list):' "/proc/${pid}/status" 2>/dev/null | sed 's/^/    /' || true

      echo "  Safe Threading/Runtime Env Vars (STRICT ALLOWLIST, credentials excluded):"
      tr '\0' '\n' < "/proc/${pid}/environ" 2>/dev/null \
        | grep -E '^(OMP_NUM_THREADS|OMP_PROC_BIND|OMP_PLACES|OMP_WAIT_POLICY|MKL_NUM_THREADS|MKL_DYNAMIC|OPENBLAS_NUM_THREADS|DNNL_VERBOSE|DNNL_MAX_CPU_ISA|MKLDNN_VERBOSE|CPU_THREADS|PADDLE_PDX_CPU_NUM_THREADS|FLAGS_use_mkldnn|FLAGS_enable_onednn_backend|FLAGS_cpu_deterministic|ACTIVE_PROFILE|MIN_MEM_AVAILABLE_MIB|VL_BACKEND|CUDA_VISIBLE_DEVICES)=' \
        | grep -viE '(TOKEN|SECRET|PASS|KEY|AUTH|COOKIE|CRED|DSN|URL|BEARER)' \
        | sort | sed 's/^/    /' || true

      echo "  Loaded OpenMP / OneDNN / MKL / BLAS Shared Libraries (Layer 1 dependency fact only):"
      grep -E 'libgomp|libiomp|libdnnl|libmkldnn|libmkl|libopenblas|libonnx|libopenvino' "/proc/${pid}/maps" 2>/dev/null \
        | awk '{print $6}' | sort -u | sed 's/^/    /' || true

      echo "  Actual Per-PID Cgroup Limits (v1/v2 memory, cpu quota, cpuset):"
      inspect_pid_cgroup "${pid}"

      echo "  Per-Thread CUMULATIVE CPU% since process start (ps -L, NOT instantaneous):"
      ps -L -p "${pid}" -o pid,tid,psr,pcpu,cputime,stat,comm --sort=-pcpu 2>/dev/null | head -n 21 | sed 's/^/    /' || true
    done
  else
    echo "No running Paddle serving PID matched on port ${PADDLE_PORT} or cmdline."
  fi

  echo ""
  echo "--- [4] Layer 2: Instantaneous Per-Thread CPU Sampling (/proc/<pid>/task/*/stat delta) ---"
  if [ -n "${MAIN_PID}" ] && [ -n "${PY_BIN}" ] && [ -x "${PY_BIN}" ]; then
    "${PY_BIN}" - "${MAIN_PID}" "${SAMPLES}" "${INTERVAL}" <<'PY' 2>&1 || true
import os
import sys
import time
from pathlib import Path

pid = int(sys.argv[1])
samples = max(1, int(sys.argv[2]))
interval = max(1, int(sys.argv[3]))
clk_tck = float(os.sysconf("SC_CLK_TCK"))

def read_proc_ticks(p: int):
    raw = Path(f"/proc/{p}/stat").read_text(encoding="utf-8", errors="replace")
    rparen = raw.rfind(")")
    fields = raw[rparen + 2:].split()
    return int(fields[11]) + int(fields[12])  # utime + stime

def read_threads(p: int):
    out = {}
    task_dir = Path(f"/proc/{p}/task")
    if not task_dir.is_dir():
        return out
    for tdir in task_dir.iterdir():
        if not tdir.name.isdigit():
            continue
        tid = int(tdir.name)
        try:
            raw = (tdir / "stat").read_text(encoding="utf-8", errors="replace")
            lparen = raw.find("(")
            rparen = raw.rfind(")")
            comm = raw[lparen + 1:rparen]
            fields = raw[rparen + 2:].split()
            ticks = int(fields[11]) + int(fields[12])
            psr = int(fields[36]) if len(fields) > 36 else -1
            aff = "?"
            for line in (tdir / "status").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("Cpus_allowed_list:"):
                    aff = line.split(":", 1)[1].strip()
                    break
            out[tid] = (ticks, psr, comm, aff)
        except OSError:
            continue
    return out

def read_rss(p: int):
    rss = hwm = "?"
    try:
        for line in Path(f"/proc/{p}/status").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("VmRSS:"):
                rss = line.split(":", 1)[1].strip()
            elif line.startswith("VmHWM:"):
                hwm = line.split(":", 1)[1].strip()
    except OSError:
        pass
    return rss, hwm

print(f"Target MAIN_PID={pid} | CLK_TCK={clk_tck} | intervals={samples} x {interval}s (INSTANTANEOUS interval CPU%, distinct from cumulative ps -L)")
for idx in range(1, samples + 1):
    try:
        t0 = time.monotonic()
        p0 = read_proc_ticks(pid)
        th0 = read_threads(pid)
        time.sleep(interval)
        t1 = time.monotonic()
        p1 = read_proc_ticks(pid)
        th1 = read_threads(pid)
    except OSError as exc:
        print(f"[Sample {idx}] stopped: {exc}")
        break
    dt = max(0.001, t1 - t0)
    proc_pct = ((p1 - p0) / clk_tck) / dt * 100.0
    rows = []
    for tid, (tk1, psr, comm, aff) in th1.items():
        tk0 = th0[tid][0] if tid in th0 else tk1
        pct = max(0.0, ((tk1 - tk0) / clk_tck) / dt * 100.0)
        rows.append((pct, tid, psr, aff, comm))
    rows.sort(key=lambda x: (-x[0], x[1]))
    active_cnt = sum(1 for r in rows if r[0] >= 5.0)
    rss, hwm = read_rss(pid)
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(f"[Sample {idx}/{samples} @ {ts}] proc_instant_cpu={proc_pct:.1f}% | total_threads={len(rows)} | active_threads(>=5%)={active_cnt} | VmRSS={rss} | VmHWM={hwm}")
    for pct, tid, psr, aff, comm in rows[:10]:
        print(f"    tid={tid:<8} instant_cpu={pct:6.1f}%  cpu_core={psr:<3} affinity={aff:<8} comm={comm}")
PY
  else
    echo "Skipped instantaneous sampling (no running Paddle PID or Python interpreter unavailable)."
  fi

  echo ""
  echo "--- [5] Layer 1: Read-Only Paddle & PaddleX Runtime Introspection ---"
  if [ -n "${PY_BIN}" ] && [ -x "${PY_BIN}" ]; then
    echo "Selected Python (priority: current/.venv -> .venv -> venv -> pid/exe -> system): ${PY_BIN}"
    "${PY_BIN}" - <<'PY' 2>&1 || true
try:
    import paddle
    print("paddle.__version__:", paddle.__version__)
    print("is_compiled_with_mkldnn:", getattr(paddle, "is_compiled_with_mkldnn", lambda: "N/A")())
    print("is_compiled_with_cuda:", getattr(paddle, "is_compiled_with_cuda", lambda: "N/A")())
    print("get_num_threads:", getattr(paddle, "get_num_threads", lambda: "N/A")())
    print("get_flags(FLAGS_use_mkldnn):", paddle.get_flags(["FLAGS_use_mkldnn"]) if hasattr(paddle, "get_flags") else "N/A")
except Exception as exc:
    print("paddle import check:", repr(exc))
try:
    import paddlex
    print("paddlex.__version__:", getattr(paddlex, "__version__", "unknown"))
except Exception as exc:
    print("paddlex import check:", repr(exc))
for mod in ("onnxruntime", "openvino", "llama_cpp"):
    try:
        m = __import__(mod)
        print(f"{mod}.__version__:", getattr(m, "__version__", "installed"))
    except Exception:
        print(f"{mod}: not installed")
PY
  else
    echo "Python interpreter not found under ${PADDLE_DIR}/current/.venv or fallbacks."
  fi

  echo ""
  echo "--- [6] Layer 3: Optional Offline Operator-Level Profiling Guide (Kylin V10, DO NOT mutate prod) ---"
  echo "# Above sections [1]-[5] are Layer 1 (System Resources) + Layer 2 (Process/Thread Sampling) ONLY."
  echo "# To obtain true Layer 3 Operator-Level Attribution offline on Kylin V10, use ONE of:"
  echo "#   Option A (Zero extra install, isolated test process, NEVER on prod 8080):"
  echo "#     DNNL_VERBOSE=1 /app/paddleocr-vl/current/.venv/bin/python -m cProfile -s cumtime <isolated_single_image_script.py>"
  echo "#     (or wrap one call with paddle.profiler.Profiler(targets=[paddle.profiler.ProfilerTarget.CPU]))"
  echo "#   Option B (Kylin local repo 'perf' if installed & kernel.perf_event_paranoid allows):"
  echo "#     perf record -F 99 -p <PID> -g -- sleep 30 && perf report --stdio --no-children | head -n 80"
  echo "#   Option C (Offline pre-transferred single-binary py-spy x86_64 musl, zero venv mutation):"
  echo "#     ./py-spy record --native -o /tmp/paddle_vl_flame.svg --pid <PID> --duration 60"
} | tee "${OUT_FILE}"

chmod 600 "${OUT_FILE}" 2>/dev/null || true
echo ""
echo "[OK] Read-only Layer 1+2 diagnostic report written to: ${OUT_FILE} (mode 0600)"
