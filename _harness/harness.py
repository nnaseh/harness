#!/usr/bin/env python3
"""Standalone, CLI-agnostic coding agent harness (Python 3.12+, stdlib-only).

Execution pipeline:
  triage (Kev shadow) -> git worktree -> ICM/YOLO stages -> verify.py loop ->
  optional gated hooks -> adversarial review -> VERIFICATION_PACKET.md
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

if sys.version_info < (3, 12):
    raise SystemExit(
        f"ERROR: harness.py requires Python 3.12+ (detected {sys.version.split()[0]})."
    )

import tomllib

# Ensure sibling module import works whether invoked from repo root or _harness/.
_HARNESS_DIR = Path(__file__).resolve().parent
if str(_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(_HARNESS_DIR))

import kev_router  # Local control-plane module

# Auto-merge is hardcoded OFF on Day 1; human approval is always mandatory.
AUTO_MERGE_HARDCODED_OFF = True


def _run_cmd(
    cmd: list[str],
    cwd: Path,
    timeout_sec: int | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )


def _get_repo_root(start: Path) -> Path:
    proc = _run_cmd(["git", "rev-parse", "--show-toplevel"], cwd=start)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(
            "Not inside a git repository. Initialize git (`git init`) and create "
            "an initial commit before running the harness."
        )
    return Path(proc.stdout.strip()).resolve()


def _load_config(config_path: Path) -> dict[str, object]:
    if not config_path.is_file():
        raise FileNotFoundError(f"Harness config not found: {config_path}")
    return tomllib.loads(config_path.read_text(encoding="utf-8"))


def _create_run_dir(runs_root: Path) -> tuple[str, Path]:
    runs_root.mkdir(parents=True, exist_ok=True)
    base_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_id = base_id
    suffix = 1
    while (runs_root / run_id).exists():
        run_id = f"{base_id}-{suffix:02d}"
        suffix += 1
    run_dir = runs_root / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_id, run_dir


def _create_worktree(repo_root: Path, run_id: str) -> tuple[Path, str]:
    head_check = _run_cmd(["git", "rev-parse", "--verify", "HEAD"], cwd=repo_root)
    if head_check.returncode != 0:
        raise RuntimeError(
            "Repository has no commits yet (`HEAD` is unborn). "
            "Make an initial commit before launching a harness worktree."
        )

    branch = f"harness/{run_id}"
    worktree_path = (repo_root.parent / f".wt-{repo_root.name}-{run_id}").resolve()
    proc = _run_cmd(
        ["git", "worktree", "add", "-b", branch, str(worktree_path), "HEAD"],
        cwd=repo_root,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"Failed to create git worktree at {worktree_path}: {err}")
    return worktree_path, branch


def _read_optional(path: Path) -> str:
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return ""


def _write_prompt(prompt_file: Path, sections: list[tuple[str, str]]) -> None:
    parts: list[str] = []
    for heading, content in sections:
        if content.strip():
            parts.append(f"## {heading}\n\n{content.strip()}\n")
    prompt_file.write_text("\n".join(parts), encoding="utf-8")


def _invoke_agent(
    stage_label: str,
    tier: str,
    template: str,
    prompt_file: Path,
    worktree_path: Path,
    timeout_sec: int,
    log_file: Path,
) -> tuple[int, str]:
    """Run an agent backend in a fresh subprocess (hard process reset per stage)."""
    rendered = template.format(prompt_file=shlex.quote(str(prompt_file)))
    started = time.monotonic()
    print(f"[harness] running {stage_label} via '{tier}' ...")

    try:
        proc = subprocess.run(
            rendered,
            shell=True,
            cwd=worktree_path,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        rc = proc.returncode
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        rc = 124
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = (
            (exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""))
            + f"\n[harness] stage timed out after {timeout_sec}s"
        )

    elapsed = time.monotonic() - started
    log_content = (
        f"# Stage: {stage_label}\n"
        f"# Tier: {tier}\n"
        f"# Command: {rendered}\n"
        f"# Exit Code: {rc}\n"
        f"# Elapsed: {elapsed:.2f}s\n\n"
        f"--- STDOUT ---\n{stdout}\n\n"
        f"--- STDERR ---\n{stderr}\n"
    )
    log_file.write_text(log_content, encoding="utf-8")
    summary = (stderr.strip() or stdout.strip())[:400]
    return rc, summary


def _run_verify(worktree_path: Path, max_verify_chars: int) -> tuple[int, str]:
    verify_script = worktree_path / "tools" / "verify.py"
    if not verify_script.is_file():
        return 1, f"FAIL: {verify_script} not found inside worktree."

    proc = _run_cmd(
        [
            sys.executable,
            str(verify_script),
            "--changed",
            "--max-chars",
            str(max_verify_chars),
        ],
        cwd=worktree_path,
    )
    output = (proc.stdout + ("\n" + proc.stderr if proc.stderr.strip() else "")).strip()
    if len(output) >= max_verify_chars:
        output = output[: max_verify_chars - 4].rstrip() + "..."
    return proc.returncode, output


def _run_holdouts(repo_root: Path, worktree_path: Path, gates: dict[str, object]) -> tuple[bool, str]:
    if not bool(gates.get("run_holdouts", False)):
        return True, "SKIPPED (gates.run_holdouts = false)"

    holdout_rel = str(gates.get("holdout_dir", "../wiki-holdouts"))
    holdout_runner = (repo_root / holdout_rel / "run.py").resolve()
    if not holdout_runner.is_file():
        return False, f"FAILED (holdout runner not found: {holdout_runner})"

    proc = _run_cmd([sys.executable, str(holdout_runner), str(worktree_path)], cwd=repo_root)
    output = (proc.stdout + "\n" + proc.stderr).strip()
    snippet = output[:600] if output else "(no output)"
    if proc.returncode == 0:
        return True, f"PASSED — {snippet}"
    return False, f"FAILED (exit {proc.returncode}) — {snippet}"


def _run_optional_hooks(worktree_path: Path, gates: dict[str, object]) -> dict[str, str]:
    statuses: dict[str, str] = {}

    if bool(gates.get("run_app_driver", False)):
        driver = worktree_path / "tools" / "app_driver.py"
        if driver.is_file():
            proc = _run_cmd([sys.executable, str(driver)], cwd=worktree_path)
            msg = (proc.stdout or proc.stderr).strip() or f"exit {proc.returncode}"
            statuses["app_driver"] = f"{'PASSED' if proc.returncode == 0 else 'FAILED'}: {msg}"
        else:
            statuses["app_driver"] = "MISSING: tools/app_driver.py not found"
    else:
        statuses["app_driver"] = "HOOK ONLY (gates.run_app_driver = false)"

    statuses["bombadil"] = (
        "HOOK ONLY (enabled in config, no runner wired yet)"
        if bool(gates.get("run_bombadil", False))
        else "HOOK ONLY (gates.run_bombadil = false)"
    )
    statuses["statechart"] = (
        "HOOK ONLY (enabled in config, no runner wired yet)"
        if bool(gates.get("run_statechart", False))
        else "HOOK ONLY (gates.run_statechart = false)"
    )

    if bool(gates.get("auto_merge", False)) and AUTO_MERGE_HARDCODED_OFF:
        print(
            "[harness] warning: gates.auto_merge is true in config.toml, "
            "but auto-merge is hardcoded OFF; human approval is required.",
            file=sys.stderr,
        )
    statuses["auto_merge"] = "OFF (hardcoded — human merge approval required)"
    return statuses


def _write_failure_trace(
    run_dir: Path,
    reason: str,
    attempts_log: list[dict[str, object]],
    worktree_path: Path,
    branch: str,
) -> Path:
    trace_path = run_dir / "FAILURE_TRACE.txt"
    lines = [
        f"HARNESS CIRCUIT BREAKER TRIPPED: {reason}",
        f"Timestamp: {datetime.now(timezone.utc).isoformat()}",
        f"Branch: {branch}",
        f"Worktree: {worktree_path}",
        "",
        "Attempt History:",
    ]
    for entry in attempts_log:
        lines.extend(
            [
                f"--- Attempt {entry['attempt']} (tier={entry['tier']}, agent_rc={entry['agent_rc']}, verify_rc={entry['verify_rc']}) ---",
                str(entry["verify_output"]),
                "",
            ]
        )
    trace_path.write_text("\n".join(lines), encoding="utf-8")
    return trace_path


def _write_verification_packet(
    run_dir: Path,
    *,
    run_id: str,
    mode: str,
    playbook: str,
    branch: str,
    worktree_path: Path,
    attempts_used: int,
    tiers_used: list[str],
    verify_output: str,
    holdout_status: str,
    hook_statuses: dict[str, str],
    kev_record: dict[str, object] | None,
    review_path: Path,
) -> Path:
    packet_path = run_dir / "VERIFICATION_PACKET.md"
    review_text = _read_optional(review_path) or "_Reviewer did not write review.md (see stage log)._"

    kev_summary = "disabled"
    if kev_record is not None:
        kev_summary = (
            f"status=`{kev_record.get('status')}`, "
            f"predictions=`{kev_record.get('predictions')}` (shadow_mode=true)"
        )

    content = f"""# Verification Packet — `{run_id}`

## Run Metadata
- **Timestamp (UTC):** {datetime.now(timezone.utc).isoformat()}
- **Mode:** `{mode}`
- **Playbook:** `{playbook}`
- **Branch:** `{branch}`
- **Worktree:** `{worktree_path}`
- **Kev Shadow Router:** {kev_summary}

## Build & Back-Pressure Summary
- **Attempts Used:** {attempts_used}
- **Tier Escalation Path:** {" -> ".join(tiers_used)}
- **`tools/verify.py --changed` Output:**
  ```text
  {verify_output}
  ```

## Gated Checks
- **Holdouts:** {holdout_status}
- **App Driver:** {hook_statuses.get("app_driver")}
- **Bombadil:** {hook_statuses.get("bombadil")}
- **Statechart:** {hook_statuses.get("statechart")}
- **Auto-Merge:** {hook_statuses.get("auto_merge")}

## Adversarial Pre-Review (`04_review`)
{review_text}

## Human Approval & Merge Instructions
Auto-merge is permanently disabled. Inspect the diff before merging:

```bash
git -C {shlex.quote(str(worktree_path))} diff HEAD
git merge --no-ff {branch}
git worktree remove {shlex.quote(str(worktree_path))}
```
"""
    packet_path.write_text(content, encoding="utf-8")
    return packet_path


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness.py",
        description="CLI-agnostic coding agent harness (worktree -> ICM/YOLO -> verify -> review).",
    )
    parser.add_argument(
        "task_file",
        type=Path,
        help="Path to the task specification markdown file.",
    )
    parser.add_argument(
        "--mode",
        choices=["icm", "yolo"],
        default="icm",
        help="Execution mode: 'icm' (staged + human spec gate) or 'yolo' (direct build).",
    )
    parser.add_argument(
        "--playbook",
        choices=["bugfix", "feature", "refactor"],
        default="feature",
        help="Execution playbook injected into Stage 03 build.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Optional path to config.toml (default: <repo>/_harness/config.toml).",
    )
    return parser


def _section(config: dict[str, object], name: str) -> dict[str, object]:
    raw = config.get(name, {})
    return dict(raw) if isinstance(raw, dict) else {}


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    task_src = args.task_file.resolve()
    if not task_src.is_file():
        print(f"ERROR: task file not found: {task_src}", file=sys.stderr)
        return 2

    try:
        repo_root = _get_repo_root(Path.cwd())
        harness_root = repo_root / "_harness"
        config_path = args.config.resolve() if args.config else harness_root / "config.toml"
        config = _load_config(config_path)
    except (OSError, RuntimeError, tomllib.TOMLDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    limits = _section(config, "limits")
    agents = _section(config, "agents")
    kev_cfg = _section(config, "kev")
    gates = _section(config, "gates")

    max_retries = int(limits.get("max_retries", 2))
    stage_timeout_sec = int(limits.get("stage_timeout_sec", 300))
    max_verify_chars = int(limits.get("max_verify_chars", 1200))

    for role in ("local_fast", "frontier", "reviewer"):
        if not isinstance(agents.get(role), str) or not str(agents[role]).strip():
            print(f"ERROR: [agents].{role} must be configured in {config_path}", file=sys.stderr)
            return 2

    # 1. Create per-run artifact directory and copy task.md.
    runs_root = harness_root / "runs"
    run_id, run_dir = _create_run_dir(runs_root)
    task_copy = run_dir / "task.md"
    shutil.copy2(task_src, task_copy)
    task_text = task_copy.read_text(encoding="utf-8")
    print(f"[harness] run_id={run_id} artifacts={run_dir}")

    # 2. Shadow-mode Kev typed router (never overrides CLI flags while shadow_mode = true).
    kev_record: dict[str, object] | None = None
    if bool(kev_cfg.get("enabled", True)):
        kev_record = kev_router.route_task(
            endpoint=str(kev_cfg.get("endpoint", "http://127.0.0.1:8000/v1/systemone")),
            task_text=task_text,
            timeout=float(kev_cfg.get("timeout_sec", 5)),
            log_path=runs_root / "kev_labels.jsonl",
            actual_mode=args.mode,
        )
        print(
            f"[harness] kev shadow status={kev_record['status']} "
            f"predictions={kev_record['predictions']}"
        )

    # 3. Create isolated git worktree on branch harness/<run_id>.
    try:
        worktree_path, branch = _create_worktree(repo_root, run_id)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"[harness] worktree={worktree_path} branch={branch}")

    stages_dir = harness_root / "stages"
    playbooks_dir = harness_root / "playbooks"
    agents_md = _read_optional(worktree_path / "AGENTS.md")
    feature_map_text = _read_optional(worktree_path / "feature-map.json")
    playbook_text = _read_optional(playbooks_dir / f"{args.playbook}.md")

    intake_path = run_dir / "intake.md"
    spec_path = run_dir / "spec.md"
    preview_path = run_dir / "preview.html"
    review_path = run_dir / "review.md"

    # 4. ICM Mode: Stage 01 (intake) -> Stage 02 (spec + preview.html) -> Human Gate.
    if args.mode == "icm":
        p1 = run_dir / "prompt_01_intake.md"
        _write_prompt(
            p1,
            [
                ("Stage Contract (01_intake)", _read_optional(stages_dir / "01_intake" / "CONTEXT.md")),
                ("Task (task.md)", task_text),
                ("Canonical Feature Map (feature-map.json)", feature_map_text),
                ("Required Output File", f"Write intake.md (max 50 lines) to: {intake_path}"),
            ],
        )
        rc1, _ = _invoke_agent(
            "01_intake",
            "frontier",
            str(agents["frontier"]),
            p1,
            worktree_path,
            stage_timeout_sec,
            run_dir / "log_01_intake.txt",
        )
        if rc1 != 0:
            print(f"ERROR: Stage 01_intake failed (exit {rc1}). See {run_dir / 'log_01_intake.txt'}", file=sys.stderr)
            return 1

        p2 = run_dir / "prompt_02_spec.md"
        _write_prompt(
            p2,
            [
                ("Stage Contract (02_spec)", _read_optional(stages_dir / "02_spec" / "CONTEXT.md")),
                ("Task (task.md)", task_text),
                ("Intake Summary (intake.md)", _read_optional(intake_path)),
                (
                    "Required Output Files",
                    f"- Write spec.md (max 80 lines) to: {spec_path}\n"
                    f"- Write self-contained preview.html to: {preview_path}",
                ),
            ],
        )
        rc2, _ = _invoke_agent(
            "02_spec",
            "frontier",
            str(agents["frontier"]),
            p2,
            worktree_path,
            stage_timeout_sec,
            run_dir / "log_02_spec.txt",
        )
        if rc2 != 0:
            print(f"ERROR: Stage 02_spec failed (exit {rc2}). See {run_dir / 'log_02_spec.txt'}", file=sys.stderr)
            return 1

        print("\n=== Human Edit / Approval Gate ===")
        print(f"  spec.md:      {spec_path}")
        print(f"  preview.html: {preview_path}")
        try:
            answer = input("Approve spec and start build? [y/N]: ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print(
                f"[harness] build aborted at human gate. Remove worktree when done:\n"
                f"  git worktree remove {shlex.quote(str(worktree_path))}"
            )
            return 0

    # 5. Stage 03 (build) + Back-Pressure Loop with 2-Retry Circuit Breaker.
    build_context = _read_optional(stages_dir / "03_build" / "CONTEXT.md")
    spec_text = _read_optional(spec_path)
    last_verify_error = ""
    verify_output = ""
    verified = False
    attempts_log: list[dict[str, object]] = []
    tiers_used: list[str] = []

    for attempt in range(max_retries + 1):
        tier = "local_fast" if attempt == 0 else "frontier"
        tiers_used.append(tier)
        prompt_file = run_dir / f"prompt_03_build_attempt_{attempt}.md"

        sections: list[tuple[str, str]] = [
            ("Stage Contract (03_build)", build_context),
            (f"Playbook ({args.playbook})", playbook_text),
            ("Judgment Rules (AGENTS.md)", agents_md),
            ("Task (task.md)", task_text),
        ]
        if spec_text:
            sections.append(("Approved Spec (spec.md)", spec_text))
        if attempt > 0 and last_verify_error:
            sections.append(
                (
                    f"Compressed Verification Failure (Retry {attempt}/{max_retries})",
                    last_verify_error,
                )
            )
        _write_prompt(prompt_file, sections)

        agent_rc, _ = _invoke_agent(
            f"03_build[attempt={attempt}]",
            tier,
            str(agents[tier]),
            prompt_file,
            worktree_path,
            stage_timeout_sec,
            run_dir / f"log_03_build_attempt_{attempt}.txt",
        )
        verify_rc, verify_output = _run_verify(worktree_path, max_verify_chars)
        attempts_log.append(
            {
                "attempt": attempt,
                "tier": tier,
                "agent_rc": agent_rc,
                "verify_rc": verify_rc,
                "verify_output": verify_output,
            }
        )
        print(f"[harness] attempt={attempt} tier={tier} verify_rc={verify_rc}: {verify_output.splitlines()[0] if verify_output else ''}")

        if verify_rc == 0:
            verified = True
            break
        last_verify_error = verify_output

    if not verified:
        trace_path = _write_failure_trace(
            run_dir,
            f"verify.py failed after {len(attempts_log)} attempt(s) (max_retries={max_retries})",
            attempts_log,
            worktree_path,
            branch,
        )
        print(f"ERROR: Circuit breaker tripped. Trace written to {trace_path}", file=sys.stderr)
        return 1

    # 6. Optional Holdout Suite & Hook-Only Gates.
    holdouts_ok, holdout_status = _run_holdouts(repo_root, worktree_path, gates)
    if not holdouts_ok:
        trace_path = _write_failure_trace(
            run_dir,
            f"Holdout suite failed: {holdout_status}",
            attempts_log,
            worktree_path,
            branch,
        )
        print(f"ERROR: Holdout gate failed. Trace written to {trace_path}", file=sys.stderr)
        return 1

    hook_statuses = _run_optional_hooks(worktree_path, gates)

    # 7. Stage 04 (Adversarial Pre-Review) + VERIFICATION_PACKET.md.
    p4 = run_dir / "prompt_04_review.md"
    review_sections: list[tuple[str, str]] = [
        ("Stage Contract (04_review)", _read_optional(stages_dir / "04_review" / "CONTEXT.md")),
        ("Judgment Rules (AGENTS.md)", agents_md),
        ("Task (task.md)", task_text),
    ]
    if spec_text:
        review_sections.append(("Approved Spec (spec.md)", spec_text))
    review_sections.append(
        (
            "Required Output File",
            f"Audit `git diff HEAD` inside {worktree_path} and write review.md (max 40 lines) to: {review_path}",
        )
    )
    _write_prompt(p4, review_sections)

    _invoke_agent(
        "04_review",
        "reviewer",
        str(agents["reviewer"]),
        p4,
        worktree_path,
        stage_timeout_sec,
        run_dir / "log_04_review.txt",
    )

    packet_path = _write_verification_packet(
        run_dir,
        run_id=run_id,
        mode=args.mode,
        playbook=args.playbook,
        branch=branch,
        worktree_path=worktree_path,
        attempts_used=len(attempts_log),
        tiers_used=tiers_used,
        verify_output=verify_output,
        holdout_status=holdout_status,
        hook_statuses=hook_statuses,
        kev_record=kev_record,
        review_path=review_path,
    )
    print(f"[harness] complete. Verification packet: {packet_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
