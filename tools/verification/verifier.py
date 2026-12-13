"""Deterministic math evaluator, Python code validator/runner, and code-safe citation checker."""

from __future__ import annotations

import ast
import math
import operator
import os
import re
import subprocess
import sys
import tempfile
from typing import Callable

_SAFE_FUNCS = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "pow": pow,
    "factorial": math.factorial,
    "floor": math.floor,
    "ceil": math.ceil,
}
_SAFE_CONSTS = {"pi": math.pi, "e": math.e}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

# Matches fenced code blocks (```...```) or inline code spans (`...`)
_CODE_SPAN_RE = re.compile(r"(```.*?```|`[^`\n]+`)", re.DOTALL)


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTS:
        return _SAFE_CONSTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        return float(_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return float(_UNARY_OPS[type(node.op)](_eval_ast(node.operand)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        args = [_eval_ast(a) for a in node.args]
        return float(_SAFE_FUNCS[node.func.id](*args))
    raise ValueError("Unsupported expression")


def safe_eval_math(expr: str) -> str | None:
    """Safely evaluate a math expression using AST (never eval/exec)."""
    cleaned = (expr or "").strip().replace("^", "**").replace(",", "")
    if not cleaned:
        return None
    try:
        tree = ast.parse(cleaned, mode="eval")
        val = _eval_ast(tree)
        if math.isfinite(val):
            if abs(val - round(val)) < 1e-9:
                return str(int(round(val)))
            return f"{val:.6g}"
    except Exception:
        return None
    return None


def _try_physics_formulas(prompt: str) -> list[str]:
    """Deterministic engineering/physics formula verification (e.g., Pascal's Law hydraulics)."""
    out: list[str] = []
    p = prompt or ""
    if re.search(r"\bhydraulic\b", p, re.I) and re.search(r"\bforce\b", p, re.I) and re.search(r"\barea\b", p, re.I):
        areas = [float(x) for x in re.findall(r"area\s+(?:of\s+)?(\d+(?:\.\d+)?)\s*(?:cm|m|mm|in)", p, re.I)]
        forces = [float(x) for x in re.findall(r"force\s+(?:of\s+)?(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:N|kN|lbf)", p.replace(",", ""), re.I)]
        if len(areas) >= 2 and len(forces) >= 1 and areas[0] > 0:
            a1, a2 = areas[0], areas[1]
            f1 = forces[0]
            f2 = f1 * (a2 / a1)
            f2_fmt = str(int(round(f2))) if abs(f2 - round(f2)) < 1e-9 else f"{f2:.6g}"
            ratio = a2 / a1
            r_fmt = str(int(round(ratio))) if abs(ratio - round(ratio)) < 1e-9 else f"{ratio:.6g}"
            out.append(
                f"Pascal's Law (F2 = F1 * A2 / A1): {f1:g} * ({a2:g} / {a1:g}) = {f1:g} * {r_fmt} = {f2_fmt} N"
            )
    return out


def evaluate_math_prompt(prompt: str) -> str:
    """Detect and deterministically compute math/physics expressions in a user prompt."""
    p = (prompt or "").strip()
    if not p:
        return ""
    results: list[str] = []

    results.extend(_try_physics_formulas(p))

    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:,\d{3})*(?:\.\d+)?)", p, re.I):
        pct = float(m.group(1))
        base = float(m.group(2).replace(",", ""))
        val = (pct / 100.0) * base
        fmt = str(int(round(val))) if abs(val - round(val)) < 1e-9 else f"{val:.6g}"
        results.append(f"{m.group(1)}% of {m.group(2)} = {fmt}")

    expr_pat = re.compile(
        r"(?:sqrt|sin|cos|tan|log10|log|exp|abs|round|factorial|pow)?\s*"
        r"[\(\d][\d\s\+\-\*/\^\.\(\),]*[\+\-\*/\^][\d\s\+\-\*/\^\.\(\),]*[\d\)]"
    )
    for m in expr_pat.finditer(p):
        raw_expr = m.group(0).strip()
        if len(raw_expr) < 3 or re.fullmatch(r"\d+-\d+-\d+", raw_expr):
            continue
        ans = safe_eval_math(raw_expr)
        if ans is not None:
            results.append(f"{raw_expr} = {ans}")

    return "\n".join(dict.fromkeys(results))


def check_python_syntax(code: str) -> tuple[bool, str]:
    """Verify Python syntax via ast.parse."""
    try:
        ast.parse(code)
        return True, ""
    except SyntaxError as exc:
        return False, f"SyntaxError line {exc.lineno}: {exc.msg}"


def execute_python_snippet(code: str, timeout: float = 5.0) -> tuple[bool, str]:
    """Run a short Python snippet in a clean subprocess with timeout."""
    ok, err = check_python_syntax(code)
    if not ok:
        return False, err
    fd, tmp_py = tempfile.mkstemp(prefix="verify_", suffix=".py")
    os.close(fd)
    try:
        with open(tmp_py, "w", encoding="utf-8") as f:
            f.write(code)
        res = subprocess.run(
            [sys.executable, tmp_py],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout or "") + (("\n" + res.stderr) if res.stderr else "")
        return res.returncode == 0, out.strip()
    except subprocess.TimeoutExpired:
        return False, f"Timed out after {timeout}s"
    finally:
        try:
            os.remove(tmp_py)
        except OSError:
            pass


def _transform_prose_only(text: str, fn: Callable[[str], str]) -> str:
    """Apply a regex/string transform ONLY to non-code prose segments (preserving fenced & inline code)."""
    if not text:
        return text
    parts = _CODE_SPAN_RE.split(text)
    out: list[str] = []
    for idx, seg in enumerate(parts):
        if idx % 2 == 1:
            # Fenced code block or inline `code` span: preserve verbatim!
            out.append(seg)
        else:
            out.append(fn(seg))
    return "".join(out)


def verify_citations(reply: str, num_sources: int) -> str:
    """Remove any fabricated [n] citations outside code blocks/spans that exceed retrieved source count."""
    if not reply:
        return reply

    def _clean_prose(seg: str) -> str:
        if num_sources <= 0:
            # Strip standalone citation markers (avoid touching identifier[0] indexing)
            return re.sub(r"(?<![A-Za-z0-9_\)\]])\s*\[\d+(?:\s*,\s*\d+)*\]", "", seg)

        def _filter_cite(m: re.Match[str]) -> str:
            nums = [int(x) for x in re.findall(r"\d+", m.group(0)) if 1 <= int(x) <= num_sources]
            return f"[{', '.join(str(n) for n in nums)}]" if nums else ""

        return re.sub(r"(?<![A-Za-z0-9_\)\]])\[\d+(?:\s*,\s*\d+)*\]", _filter_cite, seg)

    return _transform_prose_only(reply, _clean_prose)


def strip_inline_citations_prose_only(reply: str) -> str:
    """Strip inline [1], [2] footnote brackets from prose only (never corrupting array indexing in code)."""
    if not reply:
        return reply

    def _strip_prose(seg: str) -> str:
        return re.sub(r"(?<![A-Za-z0-9_\)\]])\s*\[\d+(?:\s*,\s*\d+)*\]", "", seg)

    return _transform_prose_only(reply, _strip_prose).strip()
