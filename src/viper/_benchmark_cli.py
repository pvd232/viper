"""Parse and dispatch the explicit VIPER benchmark publication commands."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import benchmarks as api


def configure(parser: argparse.ArgumentParser) -> None:
    """Register benchmark publication and selection on the main CLI parser."""
    commands = parser.add_subparsers(dest="action", required=True)
    for action, detail in (
        ("publish", "Publish one confirmation or a mean of several confirmations"),
        ("pin", "Select a published result by ID, path or original receipt"),
        ("current", "Read the current selection"),
        ("history", "Read previous promotions, newest first"),
        ("verify", "Recheck a publication or a selection with its full history"),
    ):
        command = commands.add_parser(action, help=detail, description=detail)
        command.add_argument("--root", type=Path, help="VIPER workspace path")
        if action == "publish":
            command.add_argument(
                "receipts",
                nargs="+",
                type=Path,
                help="verified benchmark receipt paths",
            )
            command.add_argument("--metric", help="metric ID to aggregate")
            command.add_argument(
                "--reduction", choices=["mean"], help="how to combine metric values"
            )
        else:
            command.add_argument("--name", help="selection name")
            if action in {"pin", "verify"}:
                command.add_argument(
                    "result",
                    nargs="?" if action == "verify" else None,
                    help="published ID, path or original receipt",
                )


def _dispatch(
    a: argparse.Namespace,
) -> api.Result | api.Promotion | tuple[api.Promotion, ...] | None:
    """Route all state changes through the public Python operations."""
    if a.action == "publish":
        if a.metric is None:
            if len(a.receipts) != 1 or a.reduction is not None:
                raise ValueError("an aggregate requires --metric")
            return api.publish(a.receipts[0], root=a.root)
        group = api.aggregate(
            a.receipts, metric=a.metric, reduction=a.reduction or "mean", root=a.root
        )
        return api.publish(group, root=a.root)
    if a.action == "pin":
        return api.pin(a.result, name=a.name, root=a.root)
    if a.action == "current":
        return api.current(name=a.name, root=a.root)
    if a.action == "history":
        return api.history(name=a.name, root=a.root)
    return api.verify(a.result, name=a.name, root=a.root)


def _render(value: api.Result | api.Promotion) -> dict[str, object]:
    """Include content IDs so the next command can use the same identity."""
    obj = {**asdict(value), "id": value.id}
    if isinstance(value, api.Promotion):
        obj["result"] = _render(value.result)
    return obj


def run(args: argparse.Namespace, *, machine: bool) -> int:
    """Emit a single JSON value and a nonzero exit code for rejected commands."""
    try:
        result = _dispatch(args)
        if isinstance(result, tuple):
            value = [_render(item) for item in result]
        else:
            value = None if result is None else _render(result)
        print(json.dumps(value, indent=None if machine else 2, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
        print(
            json.dumps({"error": str(exc)}), file=sys.stdout if machine else sys.stderr
        )
        return 1
