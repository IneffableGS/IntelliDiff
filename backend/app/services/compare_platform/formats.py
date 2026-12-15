"""Format Detection, Security Validation, and Format Adapter Registry (Phase 2-3).

Enforces DEC-05 / Tier 2 security invariants across all 6 active format families:
- Detection precedence is strictly: **binary magic signature > extension > content/MIME**.
- Rejects extension/content spoofing (e.g., non-%PDF renamed to `.pdf`, `%PDF` or ELF/PE/PNG
  disguised as `.txt`/`.py`/`.json`, text disguised as `.png`/`.jpg`).
- Active format families (6 total):
  1. `pdf` (`.pdf`)
  2. `image` (`.png`, `.jpg`, `.jpeg`, `.bmp`, `.tif`, `.tiff`, `.webp`)
  3. `text` (`.txt`, `.log`)
  4. `markdown` (`.md`, `.markdown`, `.mdx`)
  5. `structured_data` (`.json`, `.xml`, `.yaml`, `.yml`, `.csv`, `.tsv`)
  6. `code` (`.py`, `.java`, `.js`, `.jsx`, `.ts`, `.tsx`, `.sql`, `.html`, `.htm`, `.css`, `.scss`,
     `.sh`, `.bash`, `.c`, `.h`, `.cpp`, `.hpp`, `.go`, `.rs`, `.cs`, `.kt`, `.ps1`, `.ini`, `.toml`, `.properties`)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any

PDF_MAX_FILE_BYTES = 40 * 1024 * 1024  # 40 MiB per side (aligned with upload_guard.py)
IMAGE_MAX_FILE_BYTES = 40 * 1024 * 1024  # 40 MiB per side
TEXT_MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MiB per side

# Non-text / executable / archive magic signatures that must NEVER pass as text/code/structured
_FOREIGN_BINARY_MAGIC: tuple[tuple[bytes, str, str], ...] = (
    (b"GIF87a", "image_gif", "GIF 图像"),
    (b"GIF89a", "image_gif", "GIF 图像"),
    (b"PK\x03\x04", "zip_container", "ZIP/Office 压缩容器"),
    (b"MZ", "executable_pe", "Windows 可执行文件"),
    (b"\x7fELF", "executable_elf", "Linux ELF 可执行文件"),
    (b"\xca\xfe\xba\xbe", "macho_or_class", "Mach-O / Java Class 二进制"),
)


class FormatDetectionError(ValueError):
    """Structured error raised on format spoofing, unsupported format, or size breach."""

    def __init__(self, code: str, message: str, *, status_code: int = 400, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


@dataclass(frozen=True)
class PlannedFormatSpec:
    """Read-only roadmap metadata for future formats beyond Phase 3 (e.g. Office DOCX/XLSX)."""

    formatFamily: str
    displayName: str
    extensions: tuple[str, ...]
    plannedPhase: str
    active: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "formatFamily": self.formatFamily,
            "displayName": self.displayName,
            "extensions": list(self.extensions),
            "plannedPhase": self.plannedPhase,
            "active": self.active,
        }


# All Phase 2-3 core formats are now active; only future Phase 4+ office/archive formats remain planned.
PLANNED_FUTURE_FORMATS: tuple[PlannedFormatSpec, ...] = ()


@dataclass(frozen=True)
class FormatDetectionResult:
    """Result of inspecting a single file's magic header, extension, and MIME."""

    formatFamily: str
    mimeType: str
    extension: str
    detectedBy: str  # "magic" | "extension" | "content" | "mime" | "override"
    confidence: str  # "high" | "medium" | "low"
    sizeBytes: int
    supported: bool
    subformat: str | None = None
    warnings: list[str] = field(default_factory=list)
    spoofingDetected: bool = False
    spoofingReason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_extension(filename: str | None) -> str:
    if not filename:
        return ""
    cleaned = filename.replace("\\", "/").strip()
    return PurePosixPath(cleaned).suffix.lower()


def _identify_foreign_binary(header: bytes) -> tuple[str, str] | None:
    for sig, code, label in _FOREIGN_BINARY_MAGIC:
        if header.startswith(sig):
            return (code, label)
    return None


def _is_binary_payload(data: bytes) -> bool:
    if not data:
        return False
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False  # UTF-16 BOM
    sample = data[:4096]
    if b"\x00" in sample:
        return True
    ctrl = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return (ctrl / max(1, len(sample))) > 0.25


class FormatAdapter(ABC):
    """Abstract base for format-specific signature sniffers and security guards."""

    format_family: str
    display_name: str
    supported_extensions: tuple[str, ...]
    supported_mimes: tuple[str, ...]
    max_file_bytes: int
    binary_magic_required: bool = False

    @abstractmethod
    def matches_magic(self, data: bytes) -> bool:
        """Return True if raw file bytes match an authoritative binary signature."""

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        _ = (data, filename)
        return None

    @abstractmethod
    def validate_bytes(self, data: bytes, *, filename: str | None = None, content_type: str | None = None) -> None:
        """Raise FormatDetectionError on malformed or unsafe payloads."""

    def descriptor(self) -> dict[str, Any]:
        return {
            "formatFamily": self.format_family,
            "displayName": self.display_name,
            "extensions": list(self.supported_extensions),
            "mimeTypes": list(self.supported_mimes),
            "maxFileBytes": self.max_file_bytes,
            "active": True,
        }


class PdfFormatAdapter(FormatAdapter):
    """Production PDF format adapter aligned with IntelliDiff upload_guard `%PDF` checks."""

    format_family = "pdf"
    display_name = "PDF 文档"
    supported_extensions = (".pdf",)
    supported_mimes = ("application/pdf", "application/x-pdf")
    max_file_bytes = PDF_MAX_FILE_BYTES
    binary_magic_required = True

    def matches_magic(self, data: bytes) -> bool:
        if not data:
            return False
        head = data[:1024]
        return b"%PDF-" in head or b"%PDF" in head

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        _ = (data, filename)
        return "pdf"

    def validate_bytes(self, data: bytes, *, filename: str | None = None, content_type: str | None = None) -> None:
        _ = content_type
        if not data:
            raise FormatDetectionError("empty_file", f"{filename or 'PDF 文件'} 内容为空", status_code=400)
        if len(data) > self.max_file_bytes:
            mb = self.max_file_bytes // (1024 * 1024)
            raise FormatDetectionError("payload_too_large", f"{filename or 'PDF 文件'} 体积超过上限（最大 {mb} MB）", status_code=413)
        if not self.matches_magic(data):
            raise FormatDetectionError("invalid_file_magic", f"{filename or 'PDF 文件'} 文件头校验失败：非有效 %PDF 文件", status_code=400)


class ImageFormatAdapter(FormatAdapter):
    """Production image format adapter with magic-first signature verification (PNG/JPEG/BMP/TIFF/WebP)."""

    format_family = "image"
    display_name = "图像文件 (PNG / JPEG / BMP / TIFF / WebP)"
    supported_extensions = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")
    supported_mimes = ("image/png", "image/jpeg", "image/bmp", "image/tiff", "image/webp")
    max_file_bytes = IMAGE_MAX_FILE_BYTES
    binary_magic_required = True

    def _magic_subformat(self, data: bytes) -> str | None:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if data.startswith(b"\xff\xd8\xff"):
            return "jpeg"
        if data.startswith(b"BM") and len(data) >= 26:
            return "bmp"
        if data.startswith((b"II*\x00", b"MM\x00*")):
            return "tiff"
        if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
            return "webp"
        return None

    def matches_magic(self, data: bytes) -> bool:
        return self._magic_subformat(data) is not None

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        _ = filename
        return self._magic_subformat(data)

    def validate_bytes(self, data: bytes, *, filename: str | None = None, content_type: str | None = None) -> None:
        _ = content_type
        if not data:
            raise FormatDetectionError("empty_file", f"{filename or '图像文件'} 内容为空", status_code=400)
        if len(data) > self.max_file_bytes:
            mb = self.max_file_bytes // (1024 * 1024)
            raise FormatDetectionError("payload_too_large", f"{filename or '图像文件'} 体积超过上限（最大 {mb} MB）", status_code=413)
        if not self.matches_magic(data):
            raise FormatDetectionError("invalid_file_magic", f"{filename or '图像文件'} 文件头校验失败：非有效 PNG/JPEG/BMP/TIFF/WebP 图像", status_code=400)


class _TextBasedFormatAdapter(FormatAdapter):
    """Base guard for text-encoded formats rejecting binary/executable spoofing."""

    binary_magic_required = False
    max_file_bytes = TEXT_MAX_FILE_BYTES

    def matches_magic(self, data: bytes) -> bool:
        _ = data
        return False

    def validate_bytes(self, data: bytes, *, filename: str | None = None, content_type: str | None = None) -> None:
        _ = content_type
        if not data:
            raise FormatDetectionError("empty_file", f"{filename or '文件'} 内容为空", status_code=400)
        if len(data) > self.max_file_bytes:
            mb = self.max_file_bytes // (1024 * 1024)
            raise FormatDetectionError("payload_too_large", f"{filename or '文件'} 体积超过上限（最大 {mb} MB）", status_code=413)
        if _is_binary_payload(data):
            raise FormatDetectionError(
                "format_spoofing_detected",
                f"{filename or '文件'} 包含二进制控制字节或 NUL 字节，疑似二进制伪装为文本格式",
                status_code=400,
            )


class TextFormatAdapter(_TextBasedFormatAdapter):
    format_family = "text"
    display_name = "纯文本 (TXT / LOG)"
    supported_extensions = (".txt", ".log", ".text")
    supported_mimes = ("text/plain",)

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        _ = data
        ext = _extract_extension(filename)
        return "log" if ext == ".log" else "txt"


class MarkdownFormatAdapter(_TextBasedFormatAdapter):
    format_family = "markdown"
    display_name = "Markdown 文档"
    supported_extensions = (".md", ".markdown", ".mdx")
    supported_mimes = ("text/markdown", "text/x-markdown")

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        _ = (data, filename)
        return "markdown"


class StructuredDataFormatAdapter(_TextBasedFormatAdapter):
    format_family = "structured_data"
    display_name = "结构化数据 (JSON / XML / YAML / CSV)"
    supported_extensions = (".json", ".xml", ".yaml", ".yml", ".csv", ".tsv")
    supported_mimes = ("application/json", "application/xml", "text/xml", "application/x-yaml", "text/yaml", "text/csv", "text/tab-separated-values")

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        ext = _extract_extension(filename)
        if ext == ".json":
            return "json"
        if ext == ".xml":
            return "xml"
        if ext in {".yaml", ".yml"}:
            return "yaml"
        if ext in {".csv", ".tsv"}:
            return "csv"
        head = data[:256].lstrip(b"\xef\xbb\xbf \t\r\n")
        if head.startswith((b"{", b"[")):
            return "json"
        if head.startswith((b"<?xml", b"<")):
            return "xml"
        return "yaml" if (head.startswith(b"---") or b": " in head[:160]) else "csv"


_CODE_EXT_TO_LANGUAGE: dict[str, str] = {
    ".py": "python", ".pyw": "python", ".java": "java",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".sql": "sql", ".html": "html", ".htm": "html",
    ".css": "css", ".scss": "css", ".less": "css",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".go": "go", ".rs": "rust", ".cs": "csharp", ".kt": "kotlin", ".ps1": "powershell",
    ".ini": "config", ".toml": "config", ".cfg": "config", ".conf": "config", ".properties": "config", ".env": "config",
}


class CodeFormatAdapter(_TextBasedFormatAdapter):
    format_family = "code"
    display_name = "多语言源代码 (Python / Java / JS / TS / SQL / Go / Rust / C++ 等)"
    supported_extensions = tuple(_CODE_EXT_TO_LANGUAGE.keys())
    supported_mimes = (
        "text/x-python", "text/javascript", "application/javascript", "text/typescript",
        "text/x-java-source", "application/sql", "text/html", "text/css", "text/x-shellscript",
    )

    def detect_subformat(self, data: bytes, *, filename: str | None = None) -> str | None:
        _ = data
        return _CODE_EXT_TO_LANGUAGE.get(_extract_extension(filename), "config")


class FormatRegistry:
    """Explicit registry of active format adapters with strict magic-first detection."""

    def __init__(self) -> None:
        self._adapters: dict[str, FormatAdapter] = {}

    def register(self, adapter: FormatAdapter) -> None:
        key = adapter.format_family.strip().lower()
        if not key:
            raise ValueError("format_family must be non-empty")
        self._adapters[key] = adapter

    def get(self, format_family: str) -> FormatAdapter | None:
        return self._adapters.get(format_family.strip().lower())

    def list_active(self) -> list[dict[str, Any]]:
        return [adapter.descriptor() for adapter in self._adapters.values()]

    def list_planned(self) -> list[dict[str, Any]]:
        return [spec.to_dict() for spec in PLANNED_FUTURE_FORMATS]

    def detect_file(
        self,
        data: bytes,
        *,
        filename: str | None = None,
        content_type: str | None = None,
        strict: bool = True,
        format_override: str | None = None,
    ) -> FormatDetectionResult:
        """Detect file format strictly following: binary magic signature > extension > MIME."""
        ext = _extract_extension(filename)
        mime = (content_type or "").split(";")[0].strip().lower()
        size = len(data)
        warnings: list[str] = []

        if size == 0:
            if strict:
                raise FormatDetectionError("empty_file", f"{filename or '上传文件'} 内容为空", status_code=400)
            return FormatDetectionResult(
                formatFamily="unknown",
                mimeType=mime or "application/octet-stream",
                extension=ext,
                detectedBy="magic",
                confidence="low",
                sizeBytes=0,
                supported=False,
                warnings=["文件内容为空"],
            )

        # 1. Binary magic check across active binary adapters (highest precedence: PDF & Image)
        magic_adapter: FormatAdapter | None = None
        for adapter in self._adapters.values():
            if adapter.binary_magic_required and adapter.matches_magic(data):
                magic_adapter = adapter
                break

        # 2. Foreign binary / executable signature check (ELF, PE, ZIP, GIF, etc.)
        foreign = None if magic_adapter is not None else _identify_foreign_binary(data[:64])

        # 3. Extension claim check
        ext_adapter: FormatAdapter | None = None
        if ext:
            for adapter in self._adapters.values():
                if ext in adapter.supported_extensions:
                    ext_adapter = adapter
                    break

        # 4. MIME claim check
        mime_adapter: FormatAdapter | None = None
        if mime:
            for adapter in self._adapters.values():
                if mime in adapter.supported_mimes:
                    mime_adapter = adapter
                    break

        # Spoofing case A: extension claims a binary-magic format (`.pdf` or `.png`/`.jpg`) but magic disagrees
        if ext_adapter is not None and ext_adapter.binary_magic_required and magic_adapter is not ext_adapter:
            foreign_desc = (
                f"（实际文件头识别为 {magic_adapter.display_name}）"
                if magic_adapter
                else (f"（实际文件头识别为 {foreign[1]}）" if foreign else "")
            )
            reason = f"文件扩展名 {ext} 与真实文件内容签名不匹配{foreign_desc}"
            if strict:
                raise FormatDetectionError(
                    "format_spoofing_detected",
                    reason,
                    status_code=400,
                    details={"claimedExtension": ext, "claimedFormat": ext_adapter.format_family, "foreignMagic": foreign[0] if foreign else (magic_adapter.format_family if magic_adapter else None)},
                )
            return FormatDetectionResult(
                formatFamily="unknown",
                mimeType=mime or "application/octet-stream",
                extension=ext,
                detectedBy="magic",
                confidence="low",
                sizeBytes=size,
                supported=False,
                warnings=[reason],
                spoofingDetected=True,
                spoofingReason=reason,
            )

        # Spoofing case B: binary magic matches PDF or Image, but extension explicitly claims another format (e.g. `%PDF` named `.txt` or `.png`)
        if magic_adapter is not None and ext and ext not in magic_adapter.supported_extensions:
            reason = f"文件内容签名为 {magic_adapter.display_name}，但扩展名 {ext} 与之冲突"
            if strict:
                raise FormatDetectionError(
                    "format_spoofing_detected",
                    reason,
                    status_code=400,
                    details={"detectedFormat": magic_adapter.format_family, "conflictingExtension": ext},
                )
            return FormatDetectionResult(
                formatFamily=magic_adapter.format_family,
                mimeType=magic_adapter.supported_mimes[0],
                extension=ext,
                detectedBy="magic",
                confidence="medium",
                sizeBytes=size,
                supported=False,
                subformat=magic_adapter.detect_subformat(data, filename=filename),
                warnings=[reason],
                spoofingDetected=True,
                spoofingReason=reason,
            )

        # Spoofing case C: foreign executable/archive disguised with a text/code/structured extension
        if foreign is not None and ext_adapter is not None:
            reason = f"文件扩展名 {ext} 声称为 {ext_adapter.display_name}，但真实文件头为 {foreign[1]}，已拦截伪装文件"
            if strict:
                raise FormatDetectionError(
                    "format_spoofing_detected",
                    reason,
                    status_code=400,
                    details={"claimedExtension": ext, "foreignMagic": foreign[0]},
                )
            return FormatDetectionResult(
                formatFamily=foreign[0],
                mimeType=mime or "application/octet-stream",
                extension=ext,
                detectedBy="magic",
                confidence="low",
                sizeBytes=size,
                supported=False,
                warnings=[reason],
                spoofingDetected=True,
                spoofingReason=reason,
            )

        # Active binary format matched by authoritative magic signature (PDF or Image)
        if magic_adapter is not None:
            if mime and mime != "application/octet-stream" and mime not in magic_adapter.supported_mimes:
                warnings.append(f"HTTP Content-Type ({mime}) 与内容签名 ({magic_adapter.format_family}) 不一致，已按内容签名识别")
            if strict:
                magic_adapter.validate_bytes(data, filename=filename, content_type=content_type)
            return FormatDetectionResult(
                formatFamily=magic_adapter.format_family,
                mimeType=magic_adapter.supported_mimes[0],
                extension=ext or magic_adapter.supported_extensions[0],
                detectedBy="magic",
                confidence="high",
                sizeBytes=size,
                supported=True,
                subformat=magic_adapter.detect_subformat(data, filename=filename),
                warnings=warnings,
            )

        # Spoofing case D: MIME claims a binary-magic format without matching magic
        if mime_adapter is not None and mime_adapter.binary_magic_required:
            reason = f"HTTP Content-Type 声明为 {mime}，但文件内容签名不符合 {mime_adapter.display_name}"
            if strict:
                raise FormatDetectionError("format_spoofing_detected", reason, status_code=400)
            return FormatDetectionResult(
                formatFamily="unknown",
                mimeType=mime,
                extension=ext,
                detectedBy="mime",
                confidence="low",
                sizeBytes=size,
                supported=False,
                warnings=[reason],
                spoofingDetected=True,
                spoofingReason=reason,
            )

        # Explicit manual override for text-based formats (only allowed if payload is safe non-binary text!)
        if format_override and format_override.strip().lower() not in {"", "auto"}:
            ov_adapter = self.get(format_override)
            if ov_adapter is not None and not ov_adapter.binary_magic_required:
                if foreign is not None or _is_binary_payload(data):
                    reason = f"手动指定格式 {ov_adapter.format_family} 与二进制文件内容冲突"
                    if strict:
                        raise FormatDetectionError("format_spoofing_detected", reason, status_code=400)
                    return FormatDetectionResult("unknown", mime or "application/octet-stream", ext, "magic", "low", size, False, warnings=[reason], spoofingDetected=True, spoofingReason=reason)
                if strict:
                    ov_adapter.validate_bytes(data, filename=filename, content_type=content_type)
                return FormatDetectionResult(
                    formatFamily=ov_adapter.format_family,
                    mimeType=ov_adapter.supported_mimes[0],
                    extension=ext or ov_adapter.supported_extensions[0],
                    detectedBy="override",
                    confidence="high",
                    sizeBytes=size,
                    supported=True,
                    subformat=ov_adapter.detect_subformat(data, filename=filename),
                    warnings=warnings,
                )

        # Text-based format matched by extension
        if ext_adapter is not None:
            if _is_binary_payload(data):
                reason = f"文件 {filename or ext} 包含二进制/NUL 字节，无法作为 {ext_adapter.display_name} 处理"
                if strict:
                    raise FormatDetectionError("format_spoofing_detected", reason, status_code=400)
                return FormatDetectionResult("unknown", mime or "application/octet-stream", ext, "magic", "low", size, False, warnings=[reason], spoofingDetected=True, spoofingReason=reason)
            if strict:
                ext_adapter.validate_bytes(data, filename=filename, content_type=content_type)
            return FormatDetectionResult(
                formatFamily=ext_adapter.format_family,
                mimeType=ext_adapter.supported_mimes[0],
                extension=ext,
                detectedBy="extension",
                confidence="high",
                sizeBytes=size,
                supported=True,
                subformat=ext_adapter.detect_subformat(data, filename=filename),
                warnings=warnings,
            )

        # Text-based format matched by MIME when extension is absent
        if mime_adapter is not None and not _is_binary_payload(data) and foreign is None:
            if strict:
                mime_adapter.validate_bytes(data, filename=filename, content_type=content_type)
            return FormatDetectionResult(
                formatFamily=mime_adapter.format_family,
                mimeType=mime,
                extension=ext or mime_adapter.supported_extensions[0],
                detectedBy="mime",
                confidence="medium",
                sizeBytes=size,
                supported=True,
                subformat=mime_adapter.detect_subformat(data, filename=filename),
                warnings=warnings,
            )

        msg = f"暂不支持该文件格式（扩展名：{ext or '无'}，当前已启用格式：{', '.join(self._adapters.keys())}）"
        if strict:
            raise FormatDetectionError(
                "unsupported_format",
                msg,
                status_code=400,
                details={"extension": ext, "foreignMagic": foreign[0] if foreign else None},
            )
        return FormatDetectionResult(
            formatFamily=foreign[0] if foreign else "unknown",
            mimeType=mime or "application/octet-stream",
            extension=ext,
            detectedBy="magic" if foreign else ("extension" if ext else "mime"),
            confidence="low",
            sizeBytes=size,
            supported=False,
            warnings=[msg],
        )

    def detect_pair(
        self,
        baseline_bytes: bytes,
        target_bytes: bytes,
        *,
        baseline_name: str | None = None,
        target_name: str | None = None,
        baseline_mime: str | None = None,
        target_mime: str | None = None,
        strict: bool = True,
        format_override: str | None = None,
    ) -> tuple[FormatDetectionResult, FormatDetectionResult]:
        """Detect both sides and verify format compatibility."""
        left = self.detect_file(baseline_bytes, filename=baseline_name, content_type=baseline_mime, strict=strict, format_override=format_override)
        right = self.detect_file(target_bytes, filename=target_name, content_type=target_mime, strict=strict, format_override=format_override)
        if strict and left.formatFamily != right.formatFamily:
            raise FormatDetectionError(
                "format_mismatch",
                f"基准文件格式（{left.formatFamily}）与目标文件格式（{right.formatFamily}）不一致，无法执行对比",
                status_code=400,
                details={"baselineFormat": left.formatFamily, "targetFormat": right.formatFamily},
            )
        return left, right


def get_default_format_registry() -> FormatRegistry:
    """Return a FormatRegistry initialized with all 6 active Phase 2-3 format adapters."""
    registry = FormatRegistry()
    registry.register(PdfFormatAdapter())
    registry.register(ImageFormatAdapter())
    registry.register(TextFormatAdapter())
    registry.register(MarkdownFormatAdapter())
    registry.register(StructuredDataFormatAdapter())
    registry.register(CodeFormatAdapter())
    return registry
