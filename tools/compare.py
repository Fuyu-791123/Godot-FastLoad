"""Compare cold-load scenario medians in one or more generated results.csv files."""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path
import statistics


def compare(rows, base, candidate):
    if base == candidate:
        raise ValueError("Select distinct engines.")
    groups = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        label = row["engine"]
        if label not in (base, candidate):
            continue
        key = row["format"], row["strategy"], row["shape"], int(row["count"])
        samples = groups[key][label]
        trial = int(row["iteration"])
        if trial in samples:
            raise ValueError(f"Duplicate trial for {key}.")
        samples[trial] = int(row["cold_us"])
    if not groups:
        raise ValueError("No matching engines.")
    for key, samples in sorted(groups.items()):
        if set(samples[base]) != set(samples[candidate]):
            raise ValueError(f"Unpaired samples for {key}.")
        before = statistics.median(samples[base].values())
        after = statistics.median(samples[candidate].values())
        if before <= 0 or after <= 0:
            raise ValueError(f"Nonpositive duration for {key}.")
        yield key, len(samples[base]), before, after, 100 * (1 - after / before)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("files", nargs="+", type=Path)
    cli.add_argument("--base", default="stock")
    cli.add_argument("--candidate", default="both")
    cli.add_argument("--details", action="store_true", help="Show individual scenario medians")
    args = cli.parse_args()
    data = []
    groups = defaultdict(list)
    try:
        for path in args.files:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                data.extend(csv.DictReader(stream))
        for key, n, before, after, reduction in compare(data, args.base, args.candidate):
            groups[key[:2]].append(reduction)
            if args.details:
                print(*key, f"n={n}  {before:g} -> {after:g} us  {reduction:+.2f}%")
    except (OSError, ValueError, KeyError) as exc:
        cli.error(str(exc))
    print(f"Cold time reduction from {args.base} to {args.candidate} (positive is faster)")
    for key, values in groups.items():
        print(*key, f"scenarios={len(values)}  median={statistics.median(values):+.2f}%"
                    f"  range={min(values):+.2f}% to {max(values):+.2f}%")


if __name__ == "__main__":
    main()
