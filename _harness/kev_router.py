#!/usr/bin/env python3
"""Local Kev typed router client (shadow mode) and JSONL telemetry logger.

Stdlib-only (Python 3.12+). Queries a local POST /v1/systemone endpoint with a
bounded (<8,192-token / <=16,000-char) payload and logs predictions alongside
actual CLI choices without ever blocking a run when Kev is offline.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

MAX_CONTEXT_CHARS = 16000

TYPED_QUESTIONS: dict[str, list[str]] = {
    "mode": ["yolo", "icm"],
    "playbook": ["bugfix", "feature", "refactor", "docs"],
    "blast_radius": ["tier2_isolated", "tier1_core_human_gate"],
}


def _extract_predictions(raw_response: object) -> dict[str, str]:
    """Normalize supported Kev response shapes into {question: validated_choice}."""
    candidates: dict[str, object] = {}

    if isinstance(raw_response, dict):
        if isinstance(raw_response.get("predictions"), dict):
            candidates.update(raw_response["predictions"])
        elif isinstance(raw_response.get("answers"), dict):
            candidates.update(raw_response["answers"])
        elif isinstance(raw_response.get("results"), list):
            for item in raw_response["results"]:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    val = item.get("choice", item.get("answer", item.get("value")))
                    candidates[item["name"]] = val
        else:
            for key in TYPED_QUESTIONS:
                if key in raw_response:
                    candidates[key] = raw_response[key]

    validated: dict[str, str] = {}
    for question, allowed in TYPED_QUESTIONS.items():
        val = candidates.get(question)
        if isinstance(val, dict):
            val = val.get("choice", val.get("answer", val.get("label", val.get("value"))))
        if isinstance(val, str) and val in allowed:
            validated[question] = val
    return validated


def _append_jsonl(log_path: Path, record: dict[str, object]) -> None:
    """Append a single JSON record to log_path, creating parent directories if needed."""
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"[kev_router] warning: failed to write {log_path}: {exc}", file=sys.stderr)


def route_task(
    endpoint: str,
    task_text: str,
    timeout: float,
    log_path: Path | str,
    actual_mode: str,
) -> dict[str, object]:
    """Query local Kev /v1/systemone in shadow mode and log JSONL telemetry.

    Never raises on network, HTTP, timeout, or JSON errors so offline Kev never
    blocks a harness run.
    """
    log_file = Path(log_path)
    truncated = len(task_text) > MAX_CONTEXT_CHARS
    bounded_context = task_text[:MAX_CONTEXT_CHARS]

    payload = {
        "context": bounded_context,
        "questions": [
            {"name": name, "choices": choices}
            for name, choices in TYPED_QUESTIONS.items()
        ],
    }
    body = json.dumps(payload).encode("utf-8")

    started = time.monotonic()
    status = "ok"
    predictions: dict[str, str] = {}

    try:
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
            decoded = json.loads(raw_bytes.decode("utf-8"))
            predictions = _extract_predictions(decoded)
            if not predictions:
                status = "ok: empty_or_unrecognized_predictions"
    except urllib.error.HTTPError as exc:
        status = f"skipped: HTTP {exc.code} {exc.reason}"
    except urllib.error.URLError as exc:
        status = f"skipped: {exc.reason}"
    except (TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        status = f"skipped: {type(exc).__name__}: {exc}"

    latency_ms = round((time.monotonic() - started) * 1000.0, 2)
    record: dict[str, object] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "shadow_mode": True,
        "endpoint": endpoint,
        "actual_mode": actual_mode,
        "context_chars": len(bounded_context),
        "truncated": truncated,
        "latency_ms": latency_ms,
        "predictions": predictions,
    }
    _append_jsonl(log_file, record)
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Shadow-mode client for local Kev /v1/systemone task routing."
    )
    parser.add_argument("task_file", type=Path, help="Path to task markdown file.")
    parser.add_argument(
        "--endpoint",
        default="http://127.0.0.1:8000/v1/systemone",
        help="Kev systemone endpoint URL.",
    )
    parser.add_argument("--timeout", type=float, default=5.0, help="HTTP timeout in seconds.")
    parser.add_argument(
        "--log-path",
        type=Path,
        default=Path("_harness/runs/kev_labels.jsonl"),
        help="JSONL telemetry log path.",
    )
    parser.add_argument(
        "--actual-mode",
        choices=["icm", "yolo"],
        default="icm",
        help="Actual CLI execution mode for shadow comparison.",
    )
    args = parser.parse_args(argv)

    task_text = args.task_file.read_text(encoding="utf-8")
    result = route_task(
        endpoint=args.endpoint,
        task_text=task_text,
        timeout=args.timeout,
        log_path=args.log_path,
        actual_mode=args.actual_mode,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
