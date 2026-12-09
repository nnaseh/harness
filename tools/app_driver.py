#!/usr/bin/env python3
"""Hook-only application driver stub reading feature-map.json.

Stdlib-only (Python 3.12+). Remains a no-op returning exit 0 until real routes,
commands, or state-machine checks are registered in feature-map.json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


def load_feature_map(path: Path) -> dict[str, object]:
    """Load and validate minimal feature-map.json contract."""
    if not path.is_file():
        raise FileNotFoundError(f"feature-map.json not found at {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("feature-map.json root must be a JSON object")
    for key in ("routes", "commands", "invariants"):
        if key not in data or not isinstance(data[key], list):
            raise ValueError(f"feature-map.json field '{key}' must be a list")
    return data


def main(argv: list[str] | None = None) -> int:
    default_map = Path(__file__).resolve().parent.parent / "feature-map.json"
    parser = argparse.ArgumentParser(
        description="Hook-only app driver stub reading feature-map.json."
    )
    parser.add_argument(
        "--feature-map",
        type=Path,
        default=default_map,
        help="Path to feature-map.json (default: repo root feature-map.json).",
    )
    args = parser.parse_args(argv)

    try:
        feature_map = load_feature_map(args.feature_map)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: app_driver.py failed to load {args.feature_map}: {exc}", file=sys.stderr)
        return 1

    version = feature_map.get("version", "unknown")
    routes = feature_map["routes"]
    commands = feature_map["commands"]
    invariants = feature_map["invariants"]

    if not routes and not commands:
        print(
            f"HOOK ONLY: app_driver.py loaded {args.feature_map.name} "
            f"(version={version}, routes=0, commands=0, invariants={len(invariants)}) "
            "— no routes or commands populated; skipping."
        )
        return 0

    print(
        f"HOOK ONLY: app_driver.py loaded {args.feature_map.name} "
        f"(version={version}, routes={len(routes)}, commands={len(commands)}, "
        f"invariants={len(invariants)}) — driver execution not yet wired."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
