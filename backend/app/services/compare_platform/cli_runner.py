"""Stdlib-only CLI bridge for invoking authoritative Python compare engines directly.

Used by `server.ts` (AI Studio preview Node fallback) so both FastAPI and the
Node preview runtime execute the EXACT same FormatRegistry, EngineRouter, and
Phase 2-3 native comparison engines with zero duplicated diff logic.

Usage:
  python3 cli_runner.py capabilities
  python3 cli_runner.py detect <request_json_path>
  python3 cli_runner.py compare <request_json_path>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# Ensure `backend/` is on sys.path
_BACKEND_DIR = Path(__file__).resolve().parents[3]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.compare_engines.base_native import NativeCompareEnginePlugin
from app.services.compare_platform.formats import (
    FormatDetectionError,
    get_default_format_registry,
)
from app.services.compare_platform.protocol import UNIFIED_PROTOCOL_VERSION
from app.services.compare_platform.registry import (
    EngineRouteError,
    EngineRouter,
    get_default_engine_registry,
)
from app.services.compare_platform.resource_guard import (
    enforce_payload_budget,
    sanitize_filename,
)


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()


def _cmd_capabilities() -> None:
    fmt_reg = get_default_format_registry()
    eng_reg = get_default_engine_registry()
    _emit(
        {
            "ok": True,
            "data": {
                "protocolVersion": UNIFIED_PROTOCOL_VERSION,
                "activeFormats": fmt_reg.list_active(),
                "plannedFormats": fmt_reg.list_planned(),
                "engines": eng_reg.list_capabilities(),
            },
        }
    )


def _cmd_detect(req_path: Path) -> None:
    req = json.loads(req_path.read_text(encoding="utf-8"))
    fmt_reg = get_default_format_registry()
    eng_reg = get_default_engine_registry()

    b_path = Path(req["baselinePath"])
    b_bytes = b_path.read_bytes()
    t_path = Path(req["targetPath"]) if req.get("targetPath") else None
    t_bytes = t_path.read_bytes() if t_path is not None else None

    left = fmt_reg.detect_file(
        b_bytes,
        filename=sanitize_filename(req.get("baselineName"), fallback="baseline"),
        content_type=req.get("baselineMime"),
        strict=False,
        format_override=req.get("formatOverride"),
    )
    right = (
        fmt_reg.detect_file(
            t_bytes,
            filename=sanitize_filename(req.get("targetName"), fallback="target"),
            content_type=req.get("targetMime"),
            strict=False,
            format_override=req.get("formatOverride"),
        )
        if t_bytes is not None
        else None
    )

    compatible = left.supported and (right is None or (right.supported and left.formatFamily == right.formatFamily))
    matched_engine: dict[str, Any] | None = None
    if compatible:
        cands = eng_reg.list_for_format(left.formatFamily)
        if cands:
            matched_engine = cands[0].capability().to_dict()

    _emit(
        {
            "ok": True,
            "data": {
                "protocolVersion": UNIFIED_PROTOCOL_VERSION,
                "baseline": left.to_dict(),
                "target": right.to_dict() if right is not None else None,
                "compatible": compatible,
                "matchedEngine": matched_engine,
            },
        }
    )


def _cmd_compare(req_path: Path) -> None:
    req = json.loads(req_path.read_text(encoding="utf-8"))
    fmt_reg = get_default_format_registry()
    eng_reg = get_default_engine_registry()
    router = EngineRouter(eng_reg)

    b_bytes = Path(req["baselinePath"]).read_bytes()
    t_bytes = Path(req["targetPath"]).read_bytes()
    b_name = sanitize_filename(req.get("baselineName"), fallback="baseline")
    t_name = sanitize_filename(req.get("targetName"), fallback="target")

    try:
        left, _right = fmt_reg.detect_pair(
            b_bytes,
            t_bytes,
            baseline_name=b_name,
            target_name=t_name,
            baseline_mime=req.get("baselineMime"),
            target_mime=req.get("targetMime"),
            strict=True,
            format_override=req.get("formatOverride"),
        )
        routed = router.route(
            left.formatFamily,
            requested_engine_id=req.get("engineId"),
            options=req.get("options") if isinstance(req.get("options"), dict) else None,
        )
        enforce_payload_budget(routed.capability.resourceProfile, b_bytes, t_bytes)
    except (FormatDetectionError, EngineRouteError) as exc:
        _emit({"ok": False, "statusCode": exc.status_code, "code": exc.code, "message": exc.message})
        return

    plugin = routed.engine
    if not isinstance(plugin, NativeCompareEnginePlugin):
        _emit(
            {
                "ok": False,
                "statusCode": 503,
                "code": "pdf_backend_required",
                "message": "PDF 深度比对引擎依赖 FastAPI 后端及 PyMuPDF/RapidOCR 运行环境，请启动后端服务（默认端口 8011）或在 PDF 专用工作台运行。",
            }
        )
        return

    try:
        res = plugin.execute_native(
            baseline_name=b_name,
            target_name=t_name,
            baseline_bytes=b_bytes,
            target_bytes=t_bytes,
            options=routed.validatedOptions,
            task_id=req.get("taskId"),
        )
    except EngineRouteError as exc:
        _emit({"ok": False, "statusCode": exc.status_code, "code": exc.code, "message": exc.message})
        return

    _emit({"ok": True, "data": res.to_dict()})


def main() -> None:
    if len(sys.argv) < 2:
        _emit({"ok": False, "statusCode": 400, "code": "invalid_cli_args", "message": "Missing command"})
        sys.exit(1)
    cmd = sys.argv[1].strip().lower()
    try:
        if cmd == "capabilities":
            _cmd_capabilities()
        elif cmd == "detect" and len(sys.argv) >= 3:
            _cmd_detect(Path(sys.argv[2]))
        elif cmd == "compare" and len(sys.argv) >= 3:
            _cmd_compare(Path(sys.argv[2]))
        else:
            _emit({"ok": False, "statusCode": 400, "code": "unknown_command", "message": f"Unknown CLI command: {cmd}"})
            sys.exit(1)
    except Exception as exc:
        _emit({"ok": False, "statusCode": 500, "code": "internal_engine_error", "message": f"比对引擎执行异常：{exc}"})
        sys.exit(1)


if __name__ == "__main__":
    main()
