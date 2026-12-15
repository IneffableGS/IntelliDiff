#!/usr/bin/env python3
"""Install a locally supplied Linux x86-64 Instant Client and enable Thick mode."""

import argparse
import hashlib
import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


ARCHIVE_NAME = re.compile(r"instantclient-basic-linux\.x64-19\.(\d+)\.0\.0\.0dbru\.zip")
ENV_KEYS = {
    "ORACLE_CLIENT_MODE": "thick",
    "ORACLE_LIB_DIR": "",
}
ENV_LINE = re.compile(r"^[ \t]*(?:export[ \t]+)?(ORACLE_CLIENT_MODE|ORACLE_LIB_DIR)[ \t]*=")
SMOKE_CHECK = """
import sys
import oracledb
from app.core.config import Settings

if "oracle_client_mode" not in Settings.model_fields:
    sys.exit("部署包不支持 Thick，请先升级应用。")
oracledb.init_oracle_client()
version = oracledb.clientversion()
if oracledb.is_thin_mode() or version[:2] != (19, int(sys.argv[1])):
    sys.exit(f"动态加载器没有选中指定的 19c 客户端，实际版本为 {version}。")
print("Oracle Thick native client:", version)
"""


def verify_archive(archive):
    match = ARCHIVE_NAME.fullmatch(archive.name)
    if not match:
        raise ValueError("需要 Oracle Instant Client 19c Basic Linux x86_64 ZIP。")
    checksum = archive.with_name(archive.name + ".sha256")
    fields = checksum.read_text(encoding="ascii").split()
    if len(fields) != 2 or fields[1].lstrip("*") != archive.name or not re.fullmatch(
        r"[0-9a-fA-F]{64}", fields[0]
    ):
        raise ValueError("SHA256 文件须包含 Oracle 官方摘要及对应的 ZIP 文件名。")
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != fields[0].lower():
        raise ValueError("Oracle Instant Client ZIP 的 SHA256 校验失败。")
    return match[1]


def thick_env(text):
    remaining = ENV_KEYS.copy()
    output = []
    for line in text.splitlines(keepends=True):
        match = ENV_LINE.match(line)
        if not match:
            output.append(line)
        elif (key := match[1]) in remaining:
            output.append(f"{key}={remaining.pop(key)}\n")
    if remaining and output and not output[-1].endswith("\n"):
        output.append("\n")
    output.extend(f"{key}={value}\n" for key, value in remaining.items())
    return "".join(output)


def replace_file(path, data):
    metadata = path.stat() if path.exists() else None
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            if metadata:
                os.chown(temporary, metadata.st_uid, metadata.st_gid)
                os.chmod(temporary, metadata.st_mode & 0o777)
            else:
                os.chmod(temporary, 0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def install(root, archive, oracle_root, loader_config):
    release = verify_archive(archive)
    env_file = (root / ".env").resolve(strict=True)
    python = root / "backend/.venv/bin/python"
    if not python.is_file():
        raise ValueError("请先执行离线安装，准备 backend/.venv 中的 Python 和 oracledb。")
    original_env = env_file.read_bytes()
    updated_env = thick_env(original_env.decode("utf-8")).encode("utf-8")
    client = oracle_root / f"instantclient_19_{release}"
    if not client.exists():
        if shutil.which("unzip") is None:
            raise ValueError("缺少 unzip，请从麒麟 V10 同版本安装介质或内部源离线安装。")
        oracle_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".idiff-oracle-", dir=oracle_root) as stage:
            os.chmod(stage, 0o755)
            subprocess.run(["unzip", "-q", str(archive), "-d", stage], check=True)
            (Path(stage) / client.name).rename(client)
    library = client / "libclntsh.so.19.1"
    if not library.is_file():
        raise ValueError(f"客户端目录缺少 {library.name}，请检查 {client}。")
    loader_env = os.environ | {"LC_ALL": "C", "LD_LIBRARY_PATH": str(client)}
    dependencies = subprocess.run(
        ["ldd", str(library)], env=loader_env, text=True, capture_output=True, check=True
    ).stdout
    missing = [line.strip() for line in dependencies.splitlines() if "not found" in line]
    if missing:
        raise ValueError(
            "请从同版本 Linux 安装介质或内部源补齐下列共享库后重试："
            + ", ".join(missing)
        )

    old_config = loader_config.read_bytes() if loader_config.exists() else None
    new_config = f"{client}\n".encode()
    if new_config != old_config:
        replace_file(loader_config, new_config)
    try:
        subprocess.run(["ldconfig"], check=True)
        smoke_env = os.environ | {"PYTHONPATH": str(root / "backend")}
        smoke_env.pop("LD_LIBRARY_PATH", None)
        subprocess.run(
            [str(python), "-c", SMOKE_CHECK, release],
            cwd=root, env=smoke_env, check=True,
        )
        if updated_env != original_env:
            replace_file(env_file, updated_env)
    except BaseException:
        if new_config != old_config:
            if old_config is None:
                loader_config.unlink()
            else:
                replace_file(loader_config, old_config)
            subprocess.run(["ldconfig"], check=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="19c Basic ZIP，旁边须有同名 .sha256 文件")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or os.geteuid() != 0:
        parser.exit(1, "此安装命令需要 Linux x86_64 和 root 权限。\n")
    root = Path(__file__).resolve().parents[1]
    try:
        install(root, args.archive.resolve(), Path("/opt/oracle"),
                Path("/etc/ld.so.conf.d/idiff-oracle.conf"))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Oracle Thick 安装失败：{exc}\n")
    print(f"已启用 {root / '.env'} 中的 Oracle Thick 模式。请执行 Oracle 只读诊断。")


if __name__ == "__main__":
    main()
