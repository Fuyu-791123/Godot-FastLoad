"""Aggregate FastLoad trace output, dropping resource paths and unrelated log lines."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

STAGES = frozenset("""
resource full shallow parser_lookup lock read_text read_tokens parser_stage parse_text
parse_binary unpack reload analyze inheritance interface body preload compile finish
parser_cleanup static_init docs exports full_hit shallow_hit parser_hit disk_parse
""".split())
PREFIX = "GDSCRIPT_LOAD\t"


def _number(value):
    if not value.isascii() or not value.isdecimal():
        raise ValueError("expected a nonnegative integer")
    return int(value)


def summarize(lines):
    stages = {}
    roots = elapsed = longest = 0
    for line_no, line in enumerate(lines, 1):
        if not line.startswith(PREFIX):
            continue
        try:
            _, raw_elapsed, path, *fields = line.rstrip("\n\r").split("\t")
            duration = _number(raw_elapsed)
            if not path or not fields:
                raise ValueError
            seen = set()
            accounted = 0
            for field in fields:
                name, values = field.split("=")
                if name not in STAGES or name in seen:
                    raise ValueError
                seen.add(name)
                calls, own, inclusive = map(_number, values.split(","))
                if calls == 0 or own > inclusive:
                    raise ValueError
                accounted += own
                row = stages.setdefault(name, {"calls": 0, "self_us": 0, "inclusive_us": 0})
                row["calls"] += calls
                row["self_us"] += own
                row["inclusive_us"] += inclusive
            if accounted != duration:
                raise ValueError
        except ValueError:
            raise ValueError(f"Malformed or incomplete trace record on line {line_no}.") from None
        roots += 1
        elapsed += duration
        longest = max(longest, duration)
    if not roots:
        raise ValueError("No trace records found. Use a trace build with GDSCRIPT_LOAD_TRACE=1.")
    return {"roots": roots, "total_us": elapsed, "longest_us": longest,
            "stages": dict(sorted(stages.items(), key=lambda kv: (-kv[1]["self_us"], kv[0])))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, help="UTF-8 console output from one run")
    parser.add_argument("--out", type=Path, help="New JSON file. Defaults to stdout.")
    args = parser.parse_args()
    try:
        with args.log.open(encoding="utf-8-sig", errors="replace") as source:
            result = json.dumps(summarize(source), indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as sink:
                print(result, file=sink)
        else:
            print(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
