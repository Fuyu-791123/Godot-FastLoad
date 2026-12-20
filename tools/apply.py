"""Check or apply one patch set in a clean checkout of the pinned Godot tree."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess

BASE = "ed1daf0bf001b61586d9930840f2f1394092c079"
PATCH_DIR = Path(__file__).resolve().parents[1] / "patches"
SETS = {
    "fast": ("fast-load.patch", "parser-stack.patch"),
    "cache": ("fast-load.patch",),
    "parser": ("parser-stack.patch",),
    "trace": ("trace.patch",),
    "gles3": ("gles3-cache.patch",),
    "fast-gles3": ("fast-load.patch", "parser-stack.patch", "gles3-cache.patch"),
}


def prepare(root: Path, variant: str, write: bool = False):
    root = root.resolve(strict=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("Pass the Godot repository root.")
    if git("rev-parse", "HEAD") != BASE:
        raise ValueError(f"Expected Godot 4.7.2-stable at {BASE}.")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Use a fresh worktree. Staged, modified or untracked files are present.")
    paths = [str(PATCH_DIR / name) for name in SETS[variant]]
    git("apply", "--check", *paths)
    if write:
        git("apply", *paths)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("godot", type=Path)
    cli.add_argument("--variant", choices=SETS, default="fast")
    cli.add_argument("--apply", action="store_true", help="Modify files after checking. Default is check only.")
    args = cli.parse_args()
    try:
        prepare(args.godot, args.variant, args.apply)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        cli.error(str(exc))
    print("Applied" if args.apply else "Checked", *SETS[args.variant])


if __name__ == "__main__":
    main()
