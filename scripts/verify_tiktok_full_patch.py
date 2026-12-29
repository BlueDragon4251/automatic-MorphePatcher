#!/usr/bin/env python3
"""Reject an incomplete selected or applied TikTok full patch before publishing."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path


def selected_names(options):
    return Counter(
        name
        for bundle in options
        for name, config in bundle.get("patches", {}).items()
        if config.get("enabled") is True
    )


def expected_names(resolved):
    return Counter(feature["name"] for feature in resolved["features"])


def applied_names(log):
    # Morphe Desktop logs one INFO: Applied: entry per successfully applied patch.
    log = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", log)
    return Counter(re.findall(r"^.*?INFO:\s+Applied:\s*(.+?)\s*$", log, re.M))


def verify(actual, expected):
    if not expected or actual != expected:
        raise SystemExit(
            f"Incomplete full patch: expected {expected.total()}, got {actual.total()}; "
            f"missing={dict(expected - actual)}, unexpected={dict(actual - expected)}"
        )
    print(f"Verified full patch: {actual.total()}/{expected.total()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("select", "applied"))
    parser.add_argument("options", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    selected = selected_names(json.loads(args.options.read_text(encoding="utf-8")))
    if args.mode == "select":
        verify(selected, expected_names(json.loads(args.reference.read_text(encoding="utf-8"))))
    else:
        applied = applied_names(args.reference.read_text(encoding="utf-8", errors="replace"))
        verify(applied, selected)
        Path("build/tiktok-applied-patch-count.txt").write_text(f"{applied.total()}\n")


if __name__ == "__main__":
    main()
