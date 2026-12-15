"""IntelliDiff Format-Specific Comparison Engine Adapters.

Phase 1 registers ONLY the lossless PDF adapter (`PdfCompareEnginePlugin`)
wrapping the frozen `engine-v3.1-recovery-rc1` pipeline.
"""

from app.services.compare_engines.pdf_engine import PdfCompareEnginePlugin

__all__ = ["PdfCompareEnginePlugin"]
