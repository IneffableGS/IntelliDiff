#!/usr/bin/env python3
"""Build standalone Intranet Paddle Contract Evidence Collection Kit (zero-upgrade, zero-inference).

Produces:
  <out-dir>/idiff-paddle-contract-evidence-kit.tar.gz
  <out-dir>/idiff-paddle-contract-evidence-kit.tar.gz.sha256

The kit enables intranet operators to perform read-only host & API contract fact collection on
BOTH the Paddle server and the IntelliDiff server WITHOUT upgrading IntelliDiff, WITHOUT
modifying Paddle service configuration, and WITHOUT triggering model inference.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

KIT_NAME = "idiff-paddle-contract-evidence-kit"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_lf(path: Path) -> None:
    raw = path.read_bytes()
    norm = raw.replace(b"\r\n", b"\n")
    if norm != raw:
        path.write_bytes(norm)


def _git_meta(repo_dir: Path) -> tuple[str, bool]:
    try:
        sha = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "-C", str(repo_dir), "status", "--porcelain"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        )
        return sha, dirty
    except Exception:
        return "unknown", True


def _kit_readme() -> str:
    return """# IntelliDiff × PaddleOCR-VL-1.8 内网现场只读取证工具包（独立免升级版）

> **核心承诺**：本工具包**无需升级现有 IntelliDiff 系统、无需安装任何第三方 Python 依赖、无需修改 Paddle 服务配置、默认零模型推理、绝不导出任何 Token/密码**。

## 一、包含文件清单

| 文件 | 用途 | 依赖要求 |
|---|---|---|
| `collect_paddle_contract_evidence.py` | 宿主机规格（CPU/内存/Swap/cgroup/监听端口/进程/版本）与 Paddle API 只读契约采集脚本 | **仅 Python ≥ 3.8 标准库（零三方包）** |
| `profile_paddle_cpu_bottleneck.sh` | Linux Layer 1/2 只读 CPU/线程/内存/cgroup 快照脚本 | Linux 基础命令（`bash`/`ps`/`ss`/`free`） |
| `PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md` | 面向内网现场操作人员的 14 步完整联调与验收手册 | Markdown 阅读器 |
| `PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md` | 空白现场取证与 `IV-01 ~ IV-14` + 14 天 SHADOW 观察验收记录表 | Markdown / 文本编辑器 |
| `KIT_MANIFEST.json` / `SHA256SUMS` | 工具包构建指纹与全文件 SHA-256 完整性校验清单 | `sha256sum` |

## 二、快速独立执行步骤（零推理）

### 1. 完整性校验与解压（在任意隔离临时目录执行）
```bash
sha256sum --check --strict idiff-paddle-contract-evidence-kit.tar.gz.sha256
mkdir -p -m 0700 /tmp/idiff_contract_kit
tar -xzf idiff-paddle-contract-evidence-kit.tar.gz -C /tmp/idiff_contract_kit --strip-components=1
cd /tmp/idiff_contract_kit
sha256sum --check --strict --quiet SHA256SUMS
```

### 2. 在 Paddle 模型服务器（`10.154.0.54`）执行本机只读采集
```bash
# 2.1 宿主机资源（4C8G vs 8C16G）、监听地址/端口、cgroup 与 Paddle 版本（零网络、零推理）
python3 /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py --host-only --out /tmp/paddle_054_host_facts.json
bash /tmp/idiff_contract_kit/profile_paddle_cpu_bottleneck.sh --out /tmp/paddle_054_idle_diag.txt

# 2.2 本机只读 API 契约采集（将 <PORT> 替换为 2.1 实测端口；零推理）
python3 /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py \
  --base-url "http://127.0.0.1:<PORT>" \
  --allowed-hosts "127.0.0.1" \
  --out /tmp/paddle_054_local_contract.json
```

### 3. 在 IntelliDiff 服务器（`10.154.0.73`）执行跨机只读契约采集
```bash
# 使用既有 .venv 或系统 python3（>= 3.8）均可，无需升级 IntelliDiff；零推理
python3 /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py \
  --base-url "http://10.154.0.54:<PORT>" \
  --allowed-hosts "10.154.0.54" \
  --out /tmp/idiff_073_remote_contract.json
```

完整 14 步现场操作与 14 天 SHADOW 观察门禁请详见同目录 `PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md`。
"""


def build_kit(*, source_dir: Path, out_dir: Path) -> dict[str, object]:
    out_dir.mkdir(parents=True, exist_ok=True)
    git_sha, dirty = _git_meta(source_dir)

    files_to_copy = [
        (source_dir / "scripts" / "collect_paddle_contract_evidence.py", "collect_paddle_contract_evidence.py", True),
        (source_dir / "scripts" / "profile_paddle_cpu_bottleneck.sh", "profile_paddle_cpu_bottleneck.sh", True),
        (source_dir / "docs" / "PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md", "PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md", False),
        (
            source_dir / "docs" / "audit" / "PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md",
            "PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md",
            False,
        ),
    ]
    for src, _, _ in files_to_copy:
        if not src.is_file():
            raise FileNotFoundError(f"Required kit asset missing: {src}")

    tmp = Path(tempfile.mkdtemp(prefix="idiff_kit_build_"))
    try:
        stage = tmp / KIT_NAME
        stage.mkdir(parents=True, exist_ok=True)

        exec_files: set[str] = set()
        for src, rel_dst, is_exec in files_to_copy:
            dst = stage / rel_dst
            shutil.copy2(src, dst)
            _to_lf(dst)
            if is_exec:
                exec_files.add(rel_dst)

        readme_path = stage / "README.md"
        readme_path.write_text(_kit_readme().replace("\r\n", "\n"), encoding="utf-8")

        manifest = {
            "kitName": KIT_NAME,
            "version": "1.0.0",
            "builtAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "gitCommitSha": git_sha,
            "dirty": dirty,
            "pythonRequirement": ">=3.8 (standard library only; zero pip dependencies)",
            "readOnly": True,
            "defaultInferenceExecuted": False,
            "requiresSystemUpgrade": False,
            "files": sorted(p.name for p in stage.iterdir() if p.is_file()),
        }
        (stage / "KIT_MANIFEST.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        # Write SHA256SUMS covering every file except SHA256SUMS itself
        sum_lines = []
        for p in sorted(stage.iterdir()):
            if p.is_file() and p.name != "SHA256SUMS":
                sum_lines.append(f"{_sha256(p)}  {p.name}")
        (stage / "SHA256SUMS").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

        archive_path = out_dir / f"{KIT_NAME}.tar.gz"
        with tarfile.open(archive_path, "w:gz", format=tarfile.GNU_FORMAT) as tf:
            for p in sorted(stage.rglob("*")):
                rel = p.relative_to(tmp).as_posix()
                info = tf.gettarinfo(str(p), arcname=rel)
                info.uid = 0
                info.gid = 0
                info.uname = "root"
                info.gname = "root"
                if p.is_dir():
                    info.mode = 0o755
                    tf.addfile(info)
                else:
                    info.mode = 0o755 if p.name in exec_files else 0o644
                    with p.open("rb") as fh:
                        tf.addfile(info, fh)

        archive_sha = _sha256(archive_path)
        sha_path = out_dir / f"{KIT_NAME}.tar.gz.sha256"
        sha_path.write_text(f"{archive_sha}  {archive_path.name}\n", encoding="utf-8")

        return {
            "archivePath": str(archive_path),
            "sha256Path": str(sha_path),
            "sizeBytes": archive_path.stat().st_size,
            "sha256": archive_sha,
            "gitCommitSha": git_sha,
            "dirty": dirty,
            "fileCount": len(sum_lines) + 1,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone Intranet Paddle Contract Evidence Collection Kit.")
    parser.add_argument("--source-dir", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--out-dir", default=str(Path(__file__).resolve().parents[1] / "dist-offline"))
    args = parser.parse_args()
    result = build_kit(source_dir=Path(args.source_dir).resolve(), out_dir=Path(args.out_dir).resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
