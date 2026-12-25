#!/usr/bin/env bash
# ==============================================================================
# Read-Only PaddleOCR-VL-1.8 / PP-OCRv5 CPU Bottleneck Diagnostic Script
# Target Host: Kylin V10 Linux x86_64 (e.g., 10.154.0.54, /app/paddleocr-vl)
#
# STRICT SAFETY INVARIANTS:
# - 100% READ-ONLY: NEVER modifies model files, site-packages, systemd units,
#   generation_config.json, cgroup settings, or running service state.
# - Collects hardware ISA flags, cgroup v1/v2 CPU & memory limits/failcnt,
#   Swap, CPU affinity, per-thread CPU distribution, loaded OpenMP/OneDNN/MKL
#   libraries, and Paddle/PaddleX threading runtime configuration.
# ==============================================================================
set -euo pipefail

PADDLE_DIR="${PADDLE_DIR:-/app/paddleocr-vl}"
OUT_FILE="${1:-/tmp/paddle_cpu_bottleneck_diag_$(date +%Y%m%d_%H%M%S).txt}"

{
  echo "========================================================================"
  echo "IntelliDiff -> Paddle CPU Bottleneck Read-Only Diagnostics"
  echo "Captured At (UTC): $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "Hostname: $(hostname)"
  echo "PADDLE_DIR: ${PADDLE_DIR}"
  echo "========================================================================"

  echo ""
  echo "--- [1] OS, Kernel & CPU ISA Flags (AVX2 / AVX-512 / AMX / VNNI) ---"
  uname -a || true
  cat /etc/os-release 2>/dev/null || true
  lscpu 2>/dev/null || true
  grep -m1 -oE 'avx512[a-z0-9_]*|avx2|avx|fma|amx_[a-z0-9_]*|vnni' /proc/cpuinfo 2>/dev/null | sort -u | tr '\n' ' '; echo ""

  echo ""
  echo "--- [2] Host Memory & Swap ---"
  free -h || true
  grep -E '^(MemTotal|MemFree|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo 2>/dev/null || true

  echo ""
  echo "--- [3] Running Paddle Serving Process, Affinity & Thread-Level CPU ---"
  PIDS="$(pgrep -f 'paddlex|paddleocr|layout-parsing|8080' 2>/dev/null || true)"
  if [ -n "${PIDS}" ]; then
    echo "Matched PIDs: ${PIDS}"
    for pid in ${PIDS}; do
      echo ">> PID=${pid}"
      tr '\0' ' ' < "/proc/${pid}/cmdline" 2>/dev/null; echo ""
      taskset -pc "${pid}" 2>/dev/null || true
      grep -E '^(VmRSS|VmHWM|VmSwap|Threads):' "/proc/${pid}/status" 2>/dev/null || true
      echo ">> Per-thread CPU (top 20 by %CPU):"
      ps -L -p "${pid}" -o pid,tid,psr,pcpu,pmem,stat,comm --sort=-pcpu 2>/dev/null | head -n 21 || true
      echo ">> Environment threading vars (redacted):"
      tr '\0' '\n' < "/proc/${pid}/environ" 2>/dev/null \
        | grep -E '^(OMP_|MKL_|OPENBLAS_|DNNL_|MKLDNN_|CPU_|FLAGS_|PADDLE_|ACTIVE_PROFILE|MIN_MEM)' \
        | sort || true
      echo ">> Loaded OpenMP / OneDNN / MKL / BLAS shared libraries:"
      grep -E 'libgomp|libiomp|libdnnl|libmkldnn|libmkl|libopenblas|libonnx|libopenvino' "/proc/${pid}/maps" 2>/dev/null \
        | awk '{print $6}' | sort -u || true
      echo ">> Process cgroup membership:"
      cat "/proc/${pid}/cgroup" 2>/dev/null || true
    done
  else
    echo "No running Paddle serving PID matched."
  fi

  echo ""
  echo "--- [4] Systemd / cgroup v1 & v2 CPU Quota & Memory Hard Limits ---"
  for f in \
    /sys/fs/cgroup/memory/memory.limit_in_bytes \
    /sys/fs/cgroup/memory/memory.usage_in_bytes \
    /sys/fs/cgroup/memory/memory.max_usage_in_bytes \
    /sys/fs/cgroup/memory/memory.failcnt \
    /sys/fs/cgroup/cpu/cpu.cfs_quota_us \
    /sys/fs/cgroup/cpu/cpu.cfs_period_us \
    /sys/fs/cgroup/cpu/cpu.stat \
    /sys/fs/cgroup/memory.max \
    /sys/fs/cgroup/memory.current \
    /sys/fs/cgroup/memory.peak \
    /sys/fs/cgroup/cpu.max; do
    if [ -r "${f}" ]; then
      echo "${f} = $(tr '\n' ' ' < "${f}")"
    fi
  done

  echo ""
  echo "--- [5] Read-Only Paddle & PaddleX Runtime Introspection ---"
  PY_BIN=""
  for cand in "${PADDLE_DIR}/.venv/bin/python" "${PADDLE_DIR}/venv/bin/python" "$(command -v python3 || true)"; do
    if [ -n "${cand}" ] && [ -x "${cand}" ]; then
      PY_BIN="${cand}"
      break
    fi
  done
  if [ -n "${PY_BIN}" ]; then
    echo "Using Python: ${PY_BIN}"
    "${PY_BIN}" - <<'PY' 2>&1 || true
import os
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
    echo "Python interpreter not found under ${PADDLE_DIR}."
  fi

  echo ""
  echo "--- [6] Safe Read-Only Profiling Guidance (DO NOT modify production) ---"
  echo "# To capture live flamegraph during a single complex inference on PID <PID>:"
  echo "#   py-spy record -o /tmp/paddle_vl_flame.svg --pid <PID> --duration 60 --subprocesses"
  echo "# Or Linux perf (if kernel perf_event_paranoid allows):"
  echo "#   perf top -p <PID> -t <BUSY_TID>"
  echo "#   perf record -F 99 -p <PID> -g -- sleep 30 && perf report --stdio | head -n 80"
} | tee "${OUT_FILE}"

echo ""
echo "[OK] Read-only diagnostic report written to: ${OUT_FILE}"
