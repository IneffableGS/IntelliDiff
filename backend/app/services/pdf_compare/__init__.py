"""PDF 原生内容比对引擎包。"""

from typing import Any

__all__ = ["compare_pdf_bytes"]


def __getattr__(name: str) -> Any:
    if name == "compare_pdf_bytes":
        from app.services.pdf_compare.engine import compare_pdf_bytes

        return compare_pdf_bytes
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
