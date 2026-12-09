#!/usr/bin/env python3
"""Zero-token fail-fast verification gate for the coding agent harness.

Stdlib-only (Python 3.12+). Enforces universal anti-slop checks on changed files
and auto-detects stack checks (Python, Node/TS, Markdown) in strict fail-fast
order with compressed (<1,200-char / ~300-token) failure output.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

DEFAULT_MAX_CHARS = 1200
MAX_ERRORS = 3

# Built dynamically so this file does not self-match its own anti-slop rules.
_CONFLICT_START = "<" * 7
_CONFLICT_MID = "=" * 7
_CONFLICT_END = ">" * 7

_EXCUSE_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\b" + "TO" + r"DO\s*:\s*quick\s+fix\b", re.IGNORECASE),
        "EXCUSE_COMMENT",
        "Remove temporary excuse comment and implement a proper fix.",
    ),
    (
        re.compile(r"\b" + "HA" + r"CK\s*:", re.IGNORECASE),
        "EXCUSE_COMMENT",
        "Replace workaround comment with a clean, documented implementation.",
    ),
    (
        re.compile(r"\b" + "FIX" + r"ME\s*:\s*later\b", re.IGNORECASE),
        "EXCUSE_COMMENT",
        "Resolve the issue now or track it explicitly outside inline code excuses.",
    ),
]

_SUPPRESSION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"eslint" + r"-disable\b"), "eslint suppression"),
    (re.compile(r"#\s*" + r"noqa\b", re.IGNORECASE), "noqa suppression"),
    (re.compile(r"#\[\s*" + r"allow\b"), "Rust allow attribute"),
]

_ISSUE_ID_RE = re.compile(r"#\d+")
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class VerifyError:
    file: str
    line: int
    code: str
    message: str
    hint: str


def _repo_root() -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return Path(__file__).resolve().parent.parent


def _is_ignored_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    return norm.startswith("_harness/runs/") or norm == "_harness/runs"


def _collect_target_files(root: Path, check_all: bool) -> list[Path]:
    """Collect changed files (git status --porcelain) or all non-ignored files."""
    if check_all:
        proc = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            return []
        entries = [p.decode("utf-8", errors="replace") for p in proc.stdout.split(b"\0") if p]
        result: list[Path] = []
        for rel in entries:
            if _is_ignored_path(rel):
                continue
            candidate = root / rel
            if candidate.is_file():
                result.append(candidate)
        return sorted(set(result))

    proc = subprocess.run(
        ["git", "status", "--porcelain", "-uall", "-z"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return []

    tokens = proc.stdout.split(b"\0")
    files: list[Path] = []
    idx = 0
    while idx < len(tokens):
        raw = tokens[idx]
        idx += 1
        if not raw or len(raw) < 4:
            continue
        entry = raw.decode("utf-8", errors="replace")
        status = entry[:2]
        rel = entry[3:]
        # Renamed/copied entries are followed by an extra NUL-separated source path.
        if status[0] in ("R", "C") or status[1] in ("R", "C"):
            idx += 1
        if "D" in status or _is_ignored_path(rel):
            continue
        candidate = root / rel
        if candidate.is_file():
            files.append(candidate)
    return sorted(set(files))


def _read_text_lines(path: Path) -> list[str] | None:
    """Return text lines or None for binary files."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    return raw.decode("utf-8", errors="replace").splitlines()


def _check_anti_slop(root: Path, files: list[Path]) -> list[VerifyError]:
    errors: list[VerifyError] = []
    for path in files:
        lines = _read_text_lines(path)
        if lines is None:
            continue
        rel = path.relative_to(root).as_posix()
        is_markdown = path.suffix.lower() == ".md"
        in_conflict = False

        for lineno, line in enumerate(lines, start=1):
            stripped = line.lstrip()
            if stripped.startswith(_CONFLICT_START):
                in_conflict = True
                errors.append(
                    VerifyError(
                        rel,
                        lineno,
                        "CONFLICT_MARKER",
                        "Merge conflict start marker detected.",
                        "Resolve the merge conflict completely.",
                    )
                )
                continue
            if stripped.startswith(_CONFLICT_END):
                in_conflict = False
                errors.append(
                    VerifyError(
                        rel,
                        lineno,
                        "CONFLICT_MARKER",
                        "Merge conflict end marker detected.",
                        "Resolve the merge conflict completely.",
                    )
                )
                continue
            if line.strip() == _CONFLICT_MID and (in_conflict or not is_markdown):
                errors.append(
                    VerifyError(
                        rel,
                        lineno,
                        "CONFLICT_MARKER",
                        "Merge conflict separator marker detected.",
                        "Resolve the merge conflict completely.",
                    )
                )
                continue

            for pattern, code, hint in _EXCUSE_PATTERNS:
                if pattern.search(line):
                    errors.append(
                        VerifyError(
                            rel,
                            lineno,
                            code,
                            f"Excuse comment matched ({pattern.pattern}).",
                            hint,
                        )
                    )
                    break

            for pattern, label in _SUPPRESSION_PATTERNS:
                if pattern.search(line) and not _ISSUE_ID_RE.search(line):
                    errors.append(
                        VerifyError(
                            rel,
                            lineno,
                            "UNJUSTIFIED_SUPPRESSION",
                            f"Unjustified {label} without tracked issue ID.",
                            "Fix the root cause or cite an issue ID like #123 on the same line.",
                        )
                    )
                    break
    return errors


def _run_tool_command(
    root: Path,
    cmd: list[str],
    code: str,
    hint: str,
) -> list[VerifyError]:
    """Execute an external verification command and convert failure into top errors."""
    proc = subprocess.run(
        cmd,
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return []

    combined = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
    errors: list[VerifyError] = []
    loc_re = re.compile(r"^([^\s:]+):(\d+)(?::\d+)?[:\s]+(.+)$")

    for raw_line in combined:
        text = raw_line.strip()
        if not text:
            continue
        match = loc_re.match(text)
        if match:
            errors.append(
                VerifyError(
                    match.group(1),
                    int(match.group(2)),
                    code,
                    match.group(3)[:160],
                    hint,
                )
            )
        if len(errors) >= MAX_ERRORS:
            break

    if not errors:
        summary = " | ".join(line.strip() for line in combined if line.strip())[:180]
        if not summary:
            summary = f"Command exited with code {proc.returncode}: {' '.join(cmd)}"
        errors.append(VerifyError(".", 0, code, summary, hint))
    return errors


def _check_python_stack(root: Path, files: list[Path], ran: list[str]) -> list[VerifyError]:
    py_files = [p for p in files if p.suffix == ".py"]
    if py_files:
        ran.append("py_compile")
        errs = _run_tool_command(
            root,
            [sys.executable, "-m", "py_compile", *[str(p) for p in py_files]],
            "PY_SYNTAX",
            "Fix Python syntax errors before retrying.",
        )
        if errs:
            return errs

    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return []

    ruff = shutil.which("ruff")
    if ruff:
        ran.append("ruff-format")
        errs = _run_tool_command(
            root,
            [ruff, "format", "--check", "."],
            "PY_FORMAT",
            "Run `ruff format .` to fix formatting.",
        )
        if errs:
            return errs

        ran.append("ruff-lint")
        errs = _run_tool_command(
            root,
            [ruff, "check", "."],
            "PY_LINT",
            "Fix lint errors reported by `ruff check`.",
        )
        if errs:
            return errs

    mypy = shutil.which("mypy")
    if mypy:
        ran.append("mypy")
        errs = _run_tool_command(
            root,
            [mypy, "."],
            "PY_TYPECHECK",
            "Resolve mypy type errors.",
        )
        if errs:
            return errs

    pytest = shutil.which("pytest")
    has_tests = (root / "tests").is_dir() or any(
        p.name.startswith("test_") for p in py_files
    )
    if pytest and has_tests:
        ran.append("pytest")
        errs = _run_tool_command(
            root,
            [pytest, "-q"],
            "PY_TEST",
            "Fix failing unit tests reported by pytest.",
        )
        if errs:
            return errs

    return []


def _check_node_stack(root: Path, ran: list[str]) -> list[VerifyError]:
    pkg_json = root / "package.json"
    if not pkg_json.is_file():
        return []

    try:
        pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [
            VerifyError(
                "package.json",
                1,
                "NODE_CONFIG",
                f"Invalid package.json: {exc}",
                "Fix JSON syntax in package.json.",
            )
        ]

    scripts = pkg.get("scripts")
    if not isinstance(scripts, dict):
        return []

    runner = shutil.which("pnpm") or shutil.which("bun") or shutil.which("npm")
    if not runner:
        return []

    ordered_checks = [
        ("format:check", "NODE_FORMAT", "Run the project's formatter script."),
        ("lint", "NODE_LINT", "Fix linter errors reported by the lint script."),
        ("typecheck", "NODE_TYPECHECK", "Resolve TypeScript/typecheck errors."),
        ("test", "NODE_TEST", "Fix failing tests."),
    ]
    for script_name, code, hint in ordered_checks:
        if script_name in scripts:
            ran.append(f"node:{script_name}")
            errs = _run_tool_command(root, [runner, "run", script_name], code, hint)
            if errs:
                return errs
    return []


def _check_markdown(root: Path, files: list[Path], ran: list[str]) -> list[VerifyError]:
    md_files = [p for p in files if p.suffix.lower() == ".md"]
    if not md_files:
        return []

    ran.append("markdown")
    errors: list[VerifyError] = []

    for path in md_files:
        lines = _read_text_lines(path)
        if lines is None:
            continue
        rel = path.relative_to(root).as_posix()

        # Frontmatter validation when a document begins with YAML frontmatter delimiter.
        start_idx = 0
        if lines and lines[0].strip() == "---":
            closed = False
            for idx in range(1, len(lines)):
                if lines[idx].strip() == "---":
                    closed = True
                    start_idx = idx + 1
                    break
            if not closed:
                errors.append(
                    VerifyError(
                        rel,
                        1,
                        "MD_FRONTMATTER",
                        "Unclosed YAML frontmatter block.",
                        "Add a closing `---` delimiter after frontmatter fields.",
                    )
                )
                continue

        in_fence = False
        for lineno in range(start_idx + 1, len(lines) + 1):
            line = lines[lineno - 1]
            if _FENCE_RE.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue

            for match in _MD_LINK_RE.finditer(line):
                raw_target = match.group(1).strip().strip("<>")
                if not raw_target or raw_target.startswith(
                    ("#", "http://", "https://", "mailto:", "file://", "conversation://")
                ):
                    continue
                target_path_str = raw_target.split("#", 1)[0].split("?", 1)[0]
                if not target_path_str:
                    continue
                if target_path_str.startswith("/"):
                    resolved = root / target_path_str.lstrip("/")
                else:
                    resolved = (path.parent / target_path_str).resolve()
                if not resolved.exists():
                    errors.append(
                        VerifyError(
                            rel,
                            lineno,
                            "MD_BROKEN_LINK",
                            f"Broken local markdown link: {raw_target}",
                            "Update the link target to an existing file path.",
                        )
                    )
    return errors


def _format_failure(errors: list[VerifyError], max_chars: int) -> str:
    seen: set[tuple[str, int, str, str]] = set()
    unique: list[VerifyError] = []
    for err in errors:
        key = (err.file, err.line, err.code, err.message)
        if key not in seen:
            seen.add(key)
            unique.append(err)

    top = unique[:MAX_ERRORS]
    omitted = len(unique) - len(top)

    lines = [f"FAIL: verify.py found {len(unique)} unique error(s) (showing top {len(top)}):"]
    for idx, err in enumerate(top, start=1):
        loc = f"{err.file}:{err.line}" if err.line > 0 else err.file
        lines.append(f"{idx}. {loc} [{err.code}] {err.message} | Hint: {err.hint}")
    if omitted > 0:
        lines.append(f"... +{omitted} more unique error(s) omitted.")

    output = "\n".join(lines)
    limit = max(120, max_chars - 1)
    if len(output) > limit:
        output = output[: limit - 3].rstrip() + "..."
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-token fail-fast verification gate (<1,200-char failure output)."
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--changed",
        action="store_true",
        help="Check changed/untracked files from `git status --porcelain` (default).",
    )
    scope.add_argument(
        "--all",
        action="store_true",
        help="Check all tracked and non-ignored project files.",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help="Strict upper bound on failure output length (default: 1200).",
    )
    args = parser.parse_args(argv)

    started = time.monotonic()
    root = _repo_root()
    files = _collect_target_files(root, check_all=args.all)

    ran_checks: list[str] = ["anti-slop"]
    errors = _check_anti_slop(root, files)
    if not errors:
        errors = _check_python_stack(root, files, ran_checks)
    if not errors:
        errors = _check_node_stack(root, ran_checks)
    if not errors:
        errors = _check_markdown(root, files, ran_checks)

    elapsed = time.monotonic() - started
    if errors:
        print(_format_failure(errors, max_chars=args.max_chars))
        return 1

    checks_label = ", ".join(ran_checks)
    print(f"PASS: verify.py checked {len(files)} file(s) [{checks_label}] in {elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
