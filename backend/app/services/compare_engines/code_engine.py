"""Multi-Language Code Comparison Engine (`code_v1`).

Security & Capability Guarantees:
- **Strictly Static Analysis Only**: NEVER executes, imports, compiles-to-run, or
  shells out uploaded source files.
- **Priority Languages**: Python (`native_ast` via stdlib `ast`), plus Java,
  JavaScript, TypeScript, SQL, HTML, CSS, Shell, C, C++, Go, Rust (`structural_parser`
  with symbol/function/class/import/control-flow extraction), and C#, Kotlin,
  PowerShell, Config (`token_text_only` with syntax highlight + token diff).
- **Modes**: `standard`, `ignore_comments`, `ignore_format`, `ast_structural`.
- **Fail-Closed Degradation**: When syntax errors prevent AST parsing (e.g. Python
  `SyntaxError`), records an explicit syntax-error finding and degrades cleanly to
  token/line diff with honest `analysisCapability` & `coverage` reporting.
"""

from __future__ import annotations

import ast
from collections import Counter
import difflib
import hashlib
import re
import time
from pathlib import PurePosixPath
from typing import Any, Callable

from app.services.compare_platform.cancellation import check_cancelled

from app.services.compare_engines.base_native import (
    NativeCompareEnginePlugin,
    Provenance,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    build_artifact_meta,
    build_unified_result,
    deterministic_confidence,
    make_diff_id,
)
from app.services.compare_engines.text_common import MAX_TEXT_BYTES, compute_line_diff, decode_text_bytes
from app.services.compare_platform.protocol import ComparisonResult
from app.services.compare_platform.registry import (
    EngineCapability,
    EngineRouteError,
    ResourceProfile,
)

ENGINE_ID = "code_v1"
ENGINE_VERSION = "2.0.0"

ALLOWED_COMPARE_MODES = ("standard", "ignore_comments", "ignore_format", "ast_structural")

EXT_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyw": "python",
    ".java": "java",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".sql": "sql",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "css",
    ".less": "css",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".go": "go",
    ".rs": "rust",
    ".cs": "csharp",
    ".kt": "kotlin",
    ".ps1": "powershell",
    ".ini": "config",
    ".toml": "config",
    ".cfg": "config",
    ".conf": "config",
    ".properties": "config",
    ".env": "config",
}

LANGUAGE_CAPABILITY: dict[str, str] = {
    "python": "native_ast",
    "javascript": "structural_parser",
    "typescript": "structural_parser",
    "java": "structural_parser",
    "go": "structural_parser",
    "rust": "structural_parser",
    "c": "structural_parser",
    "cpp": "structural_parser",
    "sql": "structural_parser",
    "html": "structural_parser",
    "css": "structural_parser",
    "shell": "structural_parser",
    "csharp": "token_text_only",
    "kotlin": "token_text_only",
    "powershell": "token_text_only",
    "config": "token_text_only",
}

_HASH_COMMENT_LANGS = frozenset({"python", "shell", "powershell", "config"})
_SLASH_COMMENT_LANGS = frozenset({"java", "javascript", "typescript", "c", "cpp", "go", "rust", "css", "csharp", "kotlin"})
_SQL_COMMENT_LANGS = frozenset({"sql"})
_HTML_COMMENT_LANGS = frozenset({"html"})

_CODE_TOKEN_RE = re.compile(
    r"""(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"""
    r"""|(?P<number>\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)?\b)"""
    r"""|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"""
    r"""|(?P<op>==|!=|<=|>=|&&|\|\||->|=>|::|[+\-*/%=<>!&|^~?:;,.()\[\]{}])"""
)


def detect_code_language(filename: str | None, override: str | None = None) -> str:
    if override and override.strip().lower() not in {"", "auto"}:
        ov = override.strip().lower()
        return ov if ov in LANGUAGE_CAPABILITY else "config"
    ext = PurePosixPath((filename or "").replace("\\", "/")).suffix.lower()
    return EXT_TO_LANGUAGE.get(ext, "config")


def strip_comments_by_language(text: str, language: str) -> str:
    """Safely strip comments while preserving line count and string literals."""
    if language in _HTML_COMMENT_LANGS:
        return re.sub(r"<!--[\s\S]*?-->", lambda m: "\n" * m.group(0).count("\n"), text)

    out_lines: list[str] = []
    in_block = False
    in_py_triple: str | None = None
    for line in text.splitlines():
        if language in _SLASH_COMMENT_LANGS or language in _SQL_COMMENT_LANGS:
            res: list[str] = []
            i = 0
            n = len(line)
            in_str: str | None = None
            while i < n:
                ch = line[i]
                nxt = line[i + 1] if i + 1 < n else ""
                if in_block:
                    if ch == "*" and nxt == "/":
                        in_block = False
                        i += 2
                    else:
                        i += 1
                    continue
                if in_str:
                    res.append(ch)
                    if ch == "\\" and i + 1 < n:
                        res.append(line[i + 1])
                        i += 2
                        continue
                    if ch == in_str:
                        in_str = None
                    i += 1
                    continue
                if ch in {'"', "'", "`"}:
                    in_str = ch
                    res.append(ch)
                    i += 1
                    continue
                if ch == "/" and nxt == "*":
                    in_block = True
                    i += 2
                    continue
                if language in _SLASH_COMMENT_LANGS and ch == "/" and nxt == "/":
                    break
                if language in _SQL_COMMENT_LANGS and ch == "-" and nxt == "-":
                    break
                res.append(ch)
                i += 1
            out_lines.append("".join(res))
        elif language in _HASH_COMMENT_LANGS:
            res = []
            in_str = None
            i = 0
            n = len(line)
            is_python = language == "python"
            while i < n:
                ch = line[i]
                if in_py_triple:
                    if line[i : i + 3] == in_py_triple:
                        res.append(in_py_triple)
                        in_py_triple = None
                        i += 3
                        continue
                    res.append(ch)
                    if ch == "\\" and i + 1 < n:
                        res.append(line[i + 1])
                        i += 2
                        continue
                    i += 1
                    continue
                if in_str:
                    res.append(ch)
                    if ch == "\\" and i + 1 < n:
                        res.append(line[i + 1])
                        i += 2
                        continue
                    if ch == in_str:
                        in_str = None
                    i += 1
                    continue
                if is_python and line[i : i + 3] in {'"""', "'''"}:
                    in_py_triple = line[i : i + 3]
                    res.append(in_py_triple)
                    i += 3
                    continue
                if ch in {'"', "'"}:
                    in_str = ch
                    res.append(ch)
                    i += 1
                    continue
                if ch == "#":
                    break
                res.append(ch)
                i += 1
            out_lines.append("".join(res))
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def tokenize_code(text: str, language: str) -> list[dict[str, Any]]:
    """Tokenize comment-stripped code for Token Diff."""
    cleaned = strip_comments_by_language(text, language)
    tokens: list[dict[str, Any]] = []
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        for m in _CODE_TOKEN_RE.finditer(line):
            tokens.append({"kind": m.lastgroup or "other", "value": m.group(0), "line": lineno, "col": m.start() + 1})
    return tokens


def _extract_python_ast_symbols(text: str) -> tuple[list[dict[str, Any]], list[str], str | None]:
    """Extract authoritative Python AST symbols (imports, classes, functions, methods, module constants, control-flow)."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [], [], f"Python 语法错误（第 {exc.lineno or '?'} 行第 {exc.offset or '?'} 列）：{exc.msg}"
    except (ValueError, RecursionError) as exc:
        return [], [], f"Python AST 解析异常：{exc}"

    imports: list[str] = []
    symbols: list[dict[str, Any]] = []

    def _safe_unparse(node: ast.AST | None) -> str:
        if node is None:
            return ""
        if hasattr(ast, "unparse"):
            try:
                return ast.unparse(node)
            except Exception:
                pass
        return ast.dump(node, include_attributes=False)

    def _format_args(fn_args: ast.arguments) -> list[str]:
        pos_all = list(fn_args.posonlyargs) + list(fn_args.args)
        num_pos = len(pos_all)
        num_def = len(fn_args.defaults)
        def_offset = num_pos - num_def
        formatted: list[str] = []
        for idx, a in enumerate(pos_all):
            s = a.arg
            if a.annotation is not None:
                s += f": {_safe_unparse(a.annotation)}"
            if idx >= def_offset:
                s += f"={_safe_unparse(fn_args.defaults[idx - def_offset])}"
            formatted.append(s)
        if fn_args.vararg:
            s = f"*{fn_args.vararg.arg}"
            if fn_args.vararg.annotation is not None:
                s += f": {_safe_unparse(fn_args.vararg.annotation)}"
            formatted.append(s)
        for a, kw_def in zip(fn_args.kwonlyargs, fn_args.kw_defaults):
            s = a.arg
            if a.annotation is not None:
                s += f": {_safe_unparse(a.annotation)}"
            if kw_def is not None:
                s += f"={_safe_unparse(kw_def)}"
            formatted.append(s)
        if fn_args.kwarg:
            s = f"**{fn_args.kwarg.arg}"
            if fn_args.kwarg.annotation is not None:
                s += f": {_safe_unparse(fn_args.kwarg.annotation)}"
            formatted.append(s)
        return formatted

    def _control_sig(node: ast.AST) -> list[str]:
        ops: list[str] = []
        for sub in ast.walk(node):
            if isinstance(sub, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.Return, ast.Raise, ast.Assert)):
                ops.append(type(sub).__name__)
        return ops

    def _visit_body(stmts: list[ast.stmt], parent: str = "") -> None:
        for node in stmts:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(f"import {alias.name}" + (f" as {alias.asname}" if alias.asname else ""))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in node.names)
                imports.append(f"from {'.' * node.level}{mod} import {names}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qname = f"{parent}.{node.name}" if parent else node.name
                args = _format_args(node.args)
                decs = [_safe_unparse(d) for d in node.decorator_list]
                ret = _safe_unparse(node.returns)
                body_dump = ast.dump(ast.Module(body=node.body, type_ignores=[]), include_attributes=False)
                dec_prefix = (" ".join(f"@{d}" for d in decs) + " ") if decs else ""
                sig = f"{dec_prefix}{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {qname}({', '.join(args)})" + (f" -> {ret}" if ret else "")
                symbols.append(
                    {
                        "kind": "async_function" if isinstance(node, ast.AsyncFunctionDef) else ("method" if parent else "function"),
                        "name": qname,
                        "shortName": node.name,
                        "params": args,
                        "returnType": ret,
                        "decorators": decs,
                        "signature": sig,
                        "controlFlow": _control_sig(node),
                        "bodyDigest": hashlib.sha256(body_dump.encode("utf-8")).hexdigest()[:16],
                        "bodyAst": body_dump,
                        "lineStart": node.lineno,
                        "lineEnd": getattr(node, "end_lineno", node.lineno),
                    }
                )
            elif isinstance(node, ast.ClassDef):
                qname = f"{parent}.{node.name}" if parent else node.name
                bases = [_safe_unparse(b) for b in node.bases]
                decs = [_safe_unparse(d) for d in node.decorator_list]
                dec_prefix = (" ".join(f"@{d}" for d in decs) + " ") if decs else ""
                class_dump = ast.dump(node, include_attributes=False)
                symbols.append(
                    {
                        "kind": "class",
                        "name": qname,
                        "shortName": node.name,
                        "params": bases,
                        "returnType": "",
                        "decorators": decs,
                        "signature": f"{dec_prefix}class {qname}({', '.join(bases)})",
                        "controlFlow": [],
                        "bodyDigest": hashlib.sha256(class_dump.encode("utf-8")).hexdigest()[:16],
                        "bodyAst": class_dump,
                        "lineStart": node.lineno,
                        "lineEnd": getattr(node, "end_lineno", node.lineno),
                    }
                )
                _visit_body(node.body, parent=qname)
            elif not parent and isinstance(node, ast.Assign):
                val_str = _safe_unparse(node.value)
                body_dump = ast.dump(node.value, include_attributes=False)
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        symbols.append(
                            {
                                "kind": "constant",
                                "name": tgt.id,
                                "shortName": tgt.id,
                                "params": [],
                                "returnType": "",
                                "decorators": [],
                                "signature": f"{tgt.id} = {val_str}",
                                "controlFlow": [],
                                "bodyDigest": hashlib.sha256(body_dump.encode("utf-8")).hexdigest()[:16],
                                "bodyAst": body_dump,
                                "lineStart": node.lineno,
                                "lineEnd": getattr(node, "end_lineno", node.lineno),
                            }
                        )
            elif not parent and isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                ann_str = _safe_unparse(node.annotation)
                val_str = _safe_unparse(node.value) if node.value is not None else ""
                body_dump = ast.dump(node, include_attributes=False)
                sig = f"{node.target.id}: {ann_str}" + (f" = {val_str}" if val_str else "")
                symbols.append(
                    {
                        "kind": "constant",
                        "name": node.target.id,
                        "shortName": node.target.id,
                        "params": [],
                        "returnType": ann_str,
                        "decorators": [],
                        "signature": sig,
                        "controlFlow": [],
                        "bodyDigest": hashlib.sha256(body_dump.encode("utf-8")).hexdigest()[:16],
                        "bodyAst": body_dump,
                        "lineStart": node.lineno,
                        "lineEnd": getattr(node, "end_lineno", node.lineno),
                    }
                )

    _visit_body(tree.body)
    return symbols, imports, None


def _extract_brace_block(lines: list[str], start_idx: int) -> tuple[int, str]:
    """Find closing brace line for a C/Java/JS/Go/Rust/CSS declaration block."""
    depth = 0
    seen_open = False
    end_idx = start_idx
    for idx in range(start_idx, min(len(lines), start_idx + 400)):
        ln = lines[idx]
        for ch in ln:
            if ch == "{":
                depth += 1
                seen_open = True
            elif ch == "}":
                depth -= 1
        end_idx = idx
        if seen_open and depth <= 0:
            break
        if not seen_open and idx > start_idx + 4:
            break
    body = "\n".join(lines[start_idx : end_idx + 1])
    return end_idx + 1, re.sub(r"\s+", " ", body).strip()


def _extract_structural_symbols(text: str, language: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Lightweight deterministic structural symbol & import extractor for non-Python priority languages."""
    cleaned = strip_comments_by_language(text, language)
    lines = cleaned.splitlines()
    imports: list[str] = []
    symbols: list[dict[str, Any]] = []

    if language in {"javascript", "typescript"}:
        imp_re = re.compile(r"^\s*import\s+.+")
        fn_re = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)")
        cls_re = re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?(?:class|interface|type)\s+([A-Za-z_$][\w$]*)")
        arrow_re = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*(?::[^=]+)?=>")
        for idx, ln in enumerate(lines):
            if imp_re.match(ln):
                imports.append(ln.strip())
            elif m := fn_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                params = [p.strip() for p in m.group(2).split(",") if p.strip()]
                symbols.append({"kind": "function", "name": m.group(1), "shortName": m.group(1), "params": params, "signature": f"function {m.group(1)}({', '.join(params)})", "controlFlow": re.findall(r"\b(if|for|while|switch|try|return|throw)\b", body), "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})
            elif m := arrow_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                params = [p.strip() for p in m.group(2).split(",") if p.strip()]
                symbols.append({"kind": "function", "name": m.group(1), "shortName": m.group(1), "params": params, "signature": f"const {m.group(1)} = ({', '.join(params)}) =>", "controlFlow": re.findall(r"\b(if|for|while|switch|try|return|throw)\b", body), "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})
            elif m := cls_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                symbols.append({"kind": "class", "name": m.group(1), "shortName": m.group(1), "params": [], "signature": ln.strip().rstrip("{").strip(), "controlFlow": [], "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})

    elif language == "java":
        imp_re = re.compile(r"^\s*(?:package|import)\s+[^;]+;")
        cls_re = re.compile(r"^\s*(?:public|private|protected)?\s*(?:abstract|final|static)?\s*(?:class|interface|enum|record)\s+([A-Za-z_]\w*)")
        meth_re = re.compile(r"^\s*(?:public|private|protected)\s+(?:static\s+)?(?:final\s+)?[\w<>\[\],\s]+\s+([A-Za-z_]\w*)\s*\(([^)]*)\)")
        for idx, ln in enumerate(lines):
            if imp_re.match(ln):
                imports.append(ln.strip())
            elif m := cls_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                symbols.append({"kind": "class", "name": m.group(1), "shortName": m.group(1), "params": [], "signature": ln.strip().rstrip("{").strip(), "controlFlow": [], "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})
            elif m := meth_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                params = [p.strip() for p in m.group(2).split(",") if p.strip()]
                symbols.append({"kind": "method", "name": m.group(1), "shortName": m.group(1), "params": params, "signature": f"{m.group(1)}({', '.join(params)})", "controlFlow": re.findall(r"\b(if|for|while|switch|try|return|throw)\b", body), "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})

    elif language in {"go", "rust", "c", "cpp"}:
        imp_re = re.compile(r"^\s*(?:#include|import|use)\s+.+")
        fn_re = (
            re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*)\s*\(([^)]*)\)")
            if language == "go"
            else (
                re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*\(([^)]*)\)")
                if language == "rust"
                else re.compile(r"^\s*(?:static\s+|inline\s+|virtual\s+)?[\w:*&<>\s]+\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:const\s*)?\{")
            )
        )
        struct_re = re.compile(r"^\s*(?:pub\s+)?(?:type|struct|enum|trait|class)\s+([A-Za-z_]\w*)")
        for idx, ln in enumerate(lines):
            if imp_re.match(ln):
                imports.append(ln.strip())
            elif m := fn_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                params = [p.strip() for p in m.group(2).split(",") if p.strip()]
                symbols.append({"kind": "function", "name": m.group(1), "shortName": m.group(1), "params": params, "signature": f"{m.group(1)}({', '.join(params)})", "controlFlow": re.findall(r"\b(if|for|while|match|switch|return)\b", body), "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})
            elif m := struct_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                symbols.append({"kind": "type", "name": m.group(1), "shortName": m.group(1), "params": [], "signature": ln.strip().rstrip("{").strip(), "controlFlow": [], "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})

    elif language == "sql":
        # Split SQL statements by semicolon
        stmt_re = re.compile(r"(CREATE|ALTER|DROP|SELECT|INSERT|UPDATE|DELETE)\b[^;]*;?", re.IGNORECASE | re.DOTALL)
        for m in stmt_re.finditer(cleaned):
            stmt = re.sub(r"\s+", " ", m.group(0)).strip()
            line_no = cleaned[: m.start()].count("\n") + 1
            verb = m.group(1).upper()
            target_m = re.search(r"(?:TABLE|VIEW|INDEX|INTO|FROM|UPDATE)\s+([A-Za-z0-9_.`\"\[\]]+)", stmt, re.IGNORECASE)
            name = f"{verb} {target_m.group(1)}" if target_m else f"{verb}@{line_no}"
            symbols.append({"kind": "sql_statement", "name": name, "shortName": name, "params": [], "signature": stmt[:120], "controlFlow": re.findall(r"\b(WHERE|JOIN|GROUP BY|HAVING|UNION|CASE)\b", stmt, re.IGNORECASE), "bodyAst": stmt, "lineStart": line_no, "lineEnd": line_no + m.group(0).count("\n")})

    elif language == "css":
        sel_re = re.compile(r"([^{}@][^{}]*)\{([^}]*)\}", re.DOTALL)
        for m in sel_re.finditer(cleaned):
            sel = re.sub(r"\s+", " ", m.group(1)).strip()
            body = re.sub(r"\s+", " ", m.group(2)).strip()
            line_no = cleaned[: m.start()].count("\n") + 1
            if sel:
                symbols.append({"kind": "css_rule", "name": sel, "shortName": sel, "params": [], "signature": sel, "controlFlow": [], "bodyAst": body, "lineStart": line_no, "lineEnd": line_no + m.group(0).count("\n")})

    elif language == "html":
        tag_re = re.compile(r"<([A-Za-z][A-Za-z0-9-]*)\b([^>]*)>")
        for m in tag_re.finditer(cleaned):
            tag = m.group(1).lower()
            if tag in {"html", "head", "body", "header", "main", "section", "article", "nav", "footer", "form", "table", "script", "style", "div"}:
                attrs = m.group(2).strip()
                id_m = re.search(r'\bid=["\']([^"\']+)["\']', attrs)
                name = f"<{tag}#{id_m.group(1)}>" if id_m else f"<{tag}>@{cleaned[: m.start()].count(chr(10)) + 1}"
                line_no = cleaned[: m.start()].count("\n") + 1
                symbols.append({"kind": "html_element", "name": name, "shortName": tag, "params": [], "signature": f"<{tag} {attrs[:60]}>".strip(), "controlFlow": [], "bodyAst": attrs, "lineStart": line_no, "lineEnd": line_no})

    elif language == "shell":
        fn_re = re.compile(r"^\s*(?:function\s+)?([A-Za-z_]\w*)\s*\(\s*\)")
        for idx, ln in enumerate(lines):
            if m := fn_re.match(ln):
                end_ln, body = _extract_brace_block(lines, idx)
                symbols.append({"kind": "function", "name": m.group(1), "shortName": m.group(1), "params": [], "signature": f"{m.group(1)}()", "controlFlow": re.findall(r"\b(if|for|while|case|return|exit)\b", body), "bodyAst": body, "lineStart": idx + 1, "lineEnd": end_ln})

    return symbols, imports


class CodeCompareEnginePlugin(NativeCompareEnginePlugin):
    """Production multi-language static code comparison engine."""

    def capability(self) -> EngineCapability:
        return EngineCapability(
            engineId=ENGINE_ID,
            engineVersion=ENGINE_VERSION,
            displayName="多语言源代码专业对比引擎 (AST / 结构 / Token / 语法高亮)",
            formatFamilies=("code",),
            resourceProfile=ResourceProfile.LIGHT_INLINE.value,
            supportsAsync=True,
            supportsCancel=True,
            supportsReview=True,
            supportsVisualOverlay=False,
            supportsCoreFieldMatrix=False,
            allowedCompareModes=ALLOWED_COMPARE_MODES,
            allowedDocumentTypes=("auto", "python", "javascript", "typescript", "java", "sql", "go", "rust", "c", "cpp", "html", "css", "shell"),
            extraCapabilities={
                "staticOnly": True,
                "nativeAstLanguages": ["python"],
                "structuralParserLanguages": ["javascript", "typescript", "java", "go", "rust", "c", "cpp", "sql", "html", "css", "shell"],
                "tokenTextLanguages": ["csharp", "kotlin", "powershell", "config"],
                "supportsIgnoreComments": True,
                "supportsIgnoreFormat": True,
            },
        )

    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = dict(options or {})
        mode = str(opts.get("compareMode") or "ast_structural").strip().lower()
        if mode not in ALLOWED_COMPARE_MODES:
            raise EngineRouteError(
                "invalid_compare_mode",
                f"代码引擎不支持的比对模式：{mode}（允许：{', '.join(ALLOWED_COMPARE_MODES)}）",
                status_code=400,
            )
        return {
            "compareMode": mode,
            "language": str(opts.get("language") or "auto").strip().lower(),
            "ignoreComments": bool(opts.get("ignoreComments", mode in {"ignore_comments", "ignore_format"})),
            "ignoreWhitespace": bool(opts.get("ignoreWhitespace", mode == "ignore_format")),
        }

    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any] | None = None,
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ComparisonResult:
        t0 = time.perf_counter()
        check_cancelled(cancel_check, stage="init")
        if len(baseline_bytes) > MAX_TEXT_BYTES or len(target_bytes) > MAX_TEXT_BYTES:
            raise EngineRouteError(
                "payload_too_large",
                f"代码文件体积超出单次比对上限（{MAX_TEXT_BYTES // (1024 * 1024)} MiB）",
                status_code=413,
            )
        opts = self.validate_options(options)
        mode = opts["compareMode"]
        lang_a = detect_code_language(baseline_name, opts["language"])
        lang_b = detect_code_language(target_name, opts["language"])
        language = lang_a if lang_a == lang_b else (lang_a if lang_a != "config" else lang_b)
        analysis_capability = LANGUAGE_CAPABILITY.get(language, "token_text_only")

        dec_a = decode_text_bytes(baseline_bytes)
        dec_b = decode_text_bytes(target_bytes)
        check_cancelled(cancel_check, stage="decode")

        text_a_for_diff = strip_comments_by_language(dec_a.text, language) if opts["ignoreComments"] else dec_a.text
        text_b_for_diff = strip_comments_by_language(dec_b.text, language) if opts["ignoreComments"] else dec_b.text

        line_diff = compute_line_diff(
            text_a_for_diff,
            text_b_for_diff,
            ignore_whitespace=opts["ignoreWhitespace"],
            ignore_blank_lines=opts["ignoreWhitespace"],
            detect_moves=True,
        )
        check_cancelled(cancel_check, stage="line_diff")
        # Keep verbatim raw lines aligned for viewer when comments were stripped
        raw_line_diff = (
            compute_line_diff(dec_a.text, dec_b.text, ignore_whitespace=opts["ignoreWhitespace"], detect_moves=True)
            if opts["ignoreComments"]
            else line_diff
        )

        # Token diff stats with O(T) common prefix/suffix trimming
        toks_a = tokenize_code(dec_a.text, language)
        toks_b = tokenize_code(dec_b.text, language)
        vals_a = [t["value"] for t in toks_a]
        vals_b = [t["value"] for t in toks_b]
        ta_n, tb_n = len(vals_a), len(vals_b)
        t_pref = 0
        t_min = min(ta_n, tb_n)
        while t_pref < t_min and vals_a[t_pref] == vals_b[t_pref]:
            t_pref += 1
        t_suff = 0
        t_rem = t_min - t_pref
        while t_suff < t_rem and vals_a[ta_n - 1 - t_suff] == vals_b[tb_n - 1 - t_suff]:
            t_suff += 1
        mid_a = vals_a[t_pref : ta_n - t_suff]
        mid_b = vals_b[t_pref : tb_n - t_suff]
        if not mid_a and not mid_b:
            token_changes = 0
        elif max(len(mid_a), len(mid_b)) <= 20000:
            sm_tok = difflib.SequenceMatcher(a=mid_a, b=mid_b, autojunk=False)
            token_changes = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm_tok.get_opcodes() if tag != "equal")
        else:
            ca, cb = Counter(mid_a), Counter(mid_b)
            token_changes = sum((ca - cb).values()) + sum((cb - ca).values())

        differences: list[UnifiedDifference] = []
        ast_outline: list[dict[str, Any]] = []
        uninspected: list[dict[str, Any]] = []
        limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
        seq = 0
        syntax_degraded = False

        def _add_diff(
            *,
            category: str,
            change_type: str,
            severity: str,
            title: str,
            description: str,
            old_val: str,
            new_val: str,
            symbol_name: str | None = None,
            node_type: str | None = None,
            line_start: int | None = None,
            line_end: int | None = None,
            side: str = "both",
            detector: str = "code_ast_diff",
            extra: dict[str, Any] | None = None,
        ) -> None:
            nonlocal seq
            seq += 1
            did = make_diff_id("code", seq, f"{symbol_name or line_start}:{change_type}")
            differences.append(
                UnifiedDifference(
                    diffId=did,
                    category=category,
                    changeType=change_type,
                    severity=severity,
                    title=title,
                    description=description,
                    baselineValue=old_val[:1000],
                    targetValue=new_val[:1000],
                    location=UnifiedLocation(
                        side=side,
                        locationType="code_ast_node" if symbol_name else "line_range",
                        nodeType=node_type,
                        symbolName=symbol_name,
                        lineStart=line_start,
                        lineEnd=line_end,
                        regionLabel=symbol_name or (f"L{line_start}-L{line_end}" if line_start else "文件"),
                    ),
                    provenance=Provenance(engineId=ENGINE_ID, engineVersion=ENGINE_VERSION, detector=detector, channel="code"),
                    confidence=deterministic_confidence(),
                    evidences=[
                        UnifiedEvidence(
                            evidenceId=f"ev-{did}",
                            evidenceType="text_snippet",
                            detector=detector,
                            summary=description,
                            baselineSnippet=old_val[:500] or None,
                            targetSnippet=new_val[:500] or None,
                            metadata={"language": language, "symbolName": symbol_name, "nodeType": node_type, **(extra or {})},
                        )
                    ],
                    extension={"language": language, "symbolName": symbol_name, "nodeType": node_type, **(extra or {})},
                )
            )

        # Structural / AST analysis
        syms_a: list[dict[str, Any]] = []
        syms_b: list[dict[str, Any]] = []
        imps_a: list[str] = []
        imps_b: list[str] = []

        if analysis_capability == "native_ast" and language == "python":
            check_cancelled(cancel_check, stage="ast_parse")
            syms_a, imps_a, err_a = _extract_python_ast_symbols(dec_a.text)
            syms_b, imps_b, err_b = _extract_python_ast_symbols(dec_b.text)
            if err_a:
                syntax_degraded = True
                uninspected.append({"side": "baseline", "reason": "python_ast_syntax_error", "detail": err_a})
                limitations.append(f"基准 Python 文件存在语法错误，AST 结构比对已降级为行/Token 比对：{err_a}")
                _add_diff(category="syntax", change_type="parse_error", severity="critical", title="基准 Python AST 语法解析失败（已降级）", description=err_a, old_val=dec_a.text[:300], new_val="", side="baseline", detector="python_ast_parser")
            if err_b:
                syntax_degraded = True
                uninspected.append({"side": "target", "reason": "python_ast_syntax_error", "detail": err_b})
                limitations.append(f"目标 Python 文件存在语法错误，AST 结构比对已降级为行/Token 比对：{err_b}")
                _add_diff(category="syntax", change_type="parse_error", severity="critical", title="目标 Python AST 语法解析失败（已降级）", description=err_b, old_val="", new_val=dec_b.text[:300], side="target", detector="python_ast_parser")
        elif analysis_capability == "structural_parser":
            syms_a, imps_a = _extract_structural_symbols(dec_a.text, language)
            syms_b, imps_b = _extract_structural_symbols(dec_b.text, language)
            limitations.append(f"{language.upper()} 使用轻量级静态结构解析器（函数/类/导入/控制流 + Token/行比对）；完整编译器语义请以人工复核为准")
        else:
            limitations.append(f"{language.upper()} 当前采用 Token + 语法高亮文本比对能力，未启用完整 AST 语义分析")

        # Compare imports
        if imps_a != imps_b and not syntax_degraded:
            removed_imps = [x for x in imps_a if x not in imps_b]
            added_imps = [x for x in imps_b if x not in imps_a]
            if removed_imps or added_imps:
                _add_diff(
                    category="import",
                    change_type="modified",
                    severity="medium",
                    title=f"依赖导入变更（-{len(removed_imps)} / +{len(added_imps)}）",
                    description="模块导入语句发生变化",
                    old_val="\n".join(removed_imps[:15]),
                    new_val="\n".join(added_imps[:15]),
                    symbol_name="imports",
                    node_type="import",
                    line_start=1,
                    line_end=1,
                    detector="code_import_diff",
                )

        # Compare symbols (including rename & move detection and potential logic-change markers)
        if (syms_a or syms_b) and not syntax_degraded:
            map_a = {s["name"]: s for s in syms_a}
            map_b = {s["name"]: s for s in syms_b}

            only_a = [s for s in syms_a if s["name"] not in map_b]
            only_b = [s for s in syms_b if s["name"] not in map_a]

            # Detect probable renames (same kind & identical body AST under different symbol name)
            renamed_b: set[str] = set()
            renamed_a: set[str] = set()
            for sa in only_a:
                for sb in only_b:
                    if sb["name"] in renamed_b:
                        continue
                    if sa["kind"] == sb["kind"] and sa["bodyAst"] == sb["bodyAst"] and len(sa["bodyAst"]) > 15:
                        renamed_a.add(sa["name"])
                        renamed_b.add(sb["name"])
                        ast_outline.append(
                            {
                                "status": "renamed",
                                "kind": sa["kind"],
                                "name": f"{sa['name']} -> {sb['name']}",
                                "baselineLine": sa["lineStart"],
                                "targetLine": sb["lineStart"],
                                "signature": sb["signature"],
                                "logicChanged": False,
                            }
                        )
                        _add_diff(
                            category="rename",
                            change_type="renamed",
                            severity="medium",
                            title=f"符号重命名：{sa['name']} -> {sb['name']}",
                            description=f"{sa['kind']} 实现体一致但标识符由 `{sa['name']}` 重命名为 `{sb['name']}`",
                            old_val=sa["signature"],
                            new_val=sb["signature"],
                            symbol_name=sb["name"],
                            node_type=sa["kind"],
                            line_start=sb["lineStart"],
                            line_end=sb["lineEnd"],
                            detector="code_rename_detector",
                        )
                        break

            for sa in only_a:
                if sa["name"] in renamed_a:
                    continue
                ast_outline.append({"status": "removed", "kind": sa["kind"], "name": sa["name"], "baselineLine": sa["lineStart"], "targetLine": None, "signature": sa["signature"], "logicChanged": True})
                _add_diff(
                    category="symbol",
                    change_type="removed",
                    severity="high",
                    title=f"删除 {sa['kind']}：`{sa['name']}`",
                    description=f"基准 L{sa['lineStart']}–L{sa['lineEnd']} 定义的 `{sa['name']}` 在目标代码中被移除",
                    old_val=sa["signature"],
                    new_val="",
                    symbol_name=sa["name"],
                    node_type=sa["kind"],
                    line_start=sa["lineStart"],
                    line_end=sa["lineEnd"],
                    side="baseline",
                    extra={"potentialLogicChange": True},
                )

            for sb in only_b:
                if sb["name"] in renamed_b:
                    continue
                ast_outline.append({"status": "added", "kind": sb["kind"], "name": sb["name"], "baselineLine": None, "targetLine": sb["lineStart"], "signature": sb["signature"], "logicChanged": True})
                _add_diff(
                    category="symbol",
                    change_type="added",
                    severity="high",
                    title=f"新增 {sb['kind']}：`{sb['name']}`",
                    description=f"目标 L{sb['lineStart']}–L{sb['lineEnd']} 新增 `{sb['name']}`",
                    old_val="",
                    new_val=sb["signature"],
                    symbol_name=sb["name"],
                    node_type=sb["kind"],
                    line_start=sb["lineStart"],
                    line_end=sb["lineEnd"],
                    side="target",
                    extra={"potentialLogicChange": True},
                )

            # Common symbols: check signature, parameters, control-flow, body, and line movement
            for sa in syms_a:
                if sa["name"] not in map_b:
                    continue
                sb = map_b[sa["name"]]
                sig_changed = sa["signature"] != sb["signature"]
                cf_changed = sa["controlFlow"] != sb["controlFlow"]
                body_changed = sa["bodyAst"] != sb["bodyAst"]
                logic_changed = sig_changed or cf_changed or body_changed

                ast_outline.append(
                    {
                        "status": "modified" if logic_changed else ("moved" if sa["lineStart"] != sb["lineStart"] else "equal"),
                        "kind": sb["kind"],
                        "name": sb["name"],
                        "baselineLine": sa["lineStart"],
                        "targetLine": sb["lineStart"],
                        "signature": sb["signature"],
                        "logicChanged": logic_changed,
                        "controlFlowChanged": cf_changed,
                    }
                )
                if sig_changed:
                    _add_diff(
                        category="signature",
                        change_type="modified",
                        severity="high",
                        title=f"函数/类签名变更：`{sb['name']}`",
                        description=f"参数或签名由 `{sa['signature']}` 变为 `{sb['signature']}`",
                        old_val=sa["signature"],
                        new_val=sb["signature"],
                        symbol_name=sb["name"],
                        node_type=sb["kind"],
                        line_start=sb["lineStart"],
                        line_end=sb["lineEnd"],
                        extra={"potentialLogicChange": True, "baselineParams": sa["params"], "targetParams": sb["params"]},
                    )
                elif body_changed:
                    _add_diff(
                        category="logic" if cf_changed else "implementation",
                        change_type="modified",
                        severity="high" if cf_changed else "medium",
                        title=f"{'潜在逻辑/控制流变更' if cf_changed else '实现体变更'}：`{sb['name']}`",
                        description=(
                            f"`{sb['name']}` 控制流分支由 {sa['controlFlow'][:10]} 变为 {sb['controlFlow'][:10]}"
                            if cf_changed
                            else f"`{sb['name']}` 内部实现语句发生变化（L{sb['lineStart']}–L{sb['lineEnd']}）"
                        ),
                        old_val=f"{sa['signature']} (L{sa['lineStart']}-L{sa['lineEnd']})",
                        new_val=f"{sb['signature']} (L{sb['lineStart']}-L{sb['lineEnd']})",
                        symbol_name=sb["name"],
                        node_type=sb["kind"],
                        line_start=sb["lineStart"],
                        line_end=sb["lineEnd"],
                        extra={"potentialLogicChange": True, "controlFlowChanged": cf_changed},
                    )

        # Always emit line hunks that weren't captured or when in line/token/degraded mode
        if not differences or mode in {"standard", "ignore_comments", "ignore_format"} or syntax_degraded or analysis_capability == "token_text_only":
            existing_line_ranges = {(d.location.lineStart, d.location.lineEnd) for d in differences if d.location.lineStart}
            for hunk in line_diff["hunks"]:
                b_s, b_e = hunk["baselineStart"], hunk["baselineEnd"]
                t_s, t_e = hunk["targetStart"], hunk["targetEnd"]
                loc_s = t_s if hunk["changeType"] == "added" else b_s
                loc_e = t_e if hunk["changeType"] == "added" else b_e
                if (loc_s, loc_e) in existing_line_ranges and mode == "ast_structural" and not syntax_degraded:
                    continue
                old_val = "\n".join(hunk["baselineLines"])
                new_val = "\n".join(hunk["targetLines"])
                _add_diff(
                    category="code_hunk",
                    change_type=hunk["changeType"],
                    severity="medium",
                    title=f"代码片段{ {'added': '新增', 'removed': '删除', 'modified': '修改'}[hunk['changeType']] }（L{loc_s}" + (f"–L{loc_e}" if loc_e != loc_s else "") + "）",
                    description=f"基准 L{b_s}–L{b_e} -> 目标 L{t_s}–L{t_e}",
                    old_val=old_val,
                    new_val=new_val,
                    line_start=loc_s,
                    line_end=loc_e,
                    side="baseline" if hunk["changeType"] == "removed" else ("target" if hunk["changeType"] == "added" else "both"),
                    detector="code_line_token_diff",
                    extra={"baselineLineStart": b_s, "targetLineStart": t_s},
                )

        if dec_a.hadDecodeErrors:
            uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准源码存在解码替换字符"})
        if dec_b.hadDecodeErrors:
            uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标源码存在解码替换字符"})

        is_complete = (not uninspected) and (not syntax_degraded)
        coverage = UnifiedCoverageLedger(
            completeness="complete" if is_complete else "partial",
            isComplete=is_complete,
            inspectedUnits=max(line_diff["stats"]["baselineLines"], line_diff["stats"]["targetLines"]),
            totalUnits=max(line_diff["stats"]["baselineLines"], line_diff["stats"]["targetLines"]),
            uninspectedRegions=uninspected,
            channels={
                "lineDiff": "complete",
                "tokenDiff": "complete",
                "astAnalysis": "degraded_syntax_error" if syntax_degraded else analysis_capability,
            },
            limitations=limitations,
        )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        return build_unified_result(
            task_id=task_id,
            format_family="code",
            engine_id=ENGINE_ID,
            engine_version=ENGINE_VERSION,
            baseline_artifact=build_artifact_meta(baseline_name, baseline_bytes, mime="text/plain", extra={"language": lang_a, "encoding": dec_a.encoding, "lineCount": line_diff["stats"]["baselineLines"]}),
            target_artifact=build_artifact_meta(target_name, target_bytes, mime="text/plain", extra={"language": lang_b, "encoding": dec_b.encoding, "lineCount": line_diff["stats"]["targetLines"]}),
            differences=differences,
            coverage=coverage,
            extension_payload={
                "language": language,
                "analysisCapability": "token_text_only" if syntax_degraded else analysis_capability,
                "syntaxDegraded": syntax_degraded,
                "compareMode": mode,
                "options": opts,
                "stats": {
                    **line_diff["stats"],
                    "baselineTokens": len(toks_a),
                    "targetTokens": len(toks_b),
                    "tokenChanges": token_changes,
                    "baselineSymbols": len(syms_a),
                    "targetSymbols": len(syms_b),
                },
                "astOutline": ast_outline[:500],
                "alignedRows": raw_line_diff["alignedRows"][:4000],
                "previewTruncated": raw_line_diff["previewTruncated"],
            },
            detector_name="python_ast_diff" if analysis_capability == "native_ast" else "code_structural_diff",
            channel="code",
            requires_review=syntax_degraded,
            force_review=syntax_degraded,
            extra_summary={
                "language": language,
                "analysisCapability": "token_text_only" if syntax_degraded else analysis_capability,
                "tokenChanges": token_changes,
            },
            elapsed_ms=elapsed_ms,
        )
