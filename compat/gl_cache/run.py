"""Exercise a real GL backend with temporary, independent shader-cache directories."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import statistics
import struct
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
CONFIG = """config_version=5
[application]
config/name="Shader Cache Check"
[display]
window/size/viewport_width=320
window/size/viewport_height=160
window/vsync/vsync_mode=0
[rendering]
renderer/rendering_method="gl_compatibility"
"""


def read_layout(data: bytes):
    """Parse the upstream GLSC v3 container. Program bytes are driver-specific."""
    if data[:4] != b"GLSC":
        raise ValueError("Missing GLSC header")
    version, count = struct.unpack_from("<II", data, 4)
    if version != 3 or not 0 < count <= len(data) // 4:
        raise ValueError("Invalid GLSC header")
    offset = 12
    variants = []
    for _ in range(count):
        num, = struct.unpack_from("<I", data, offset)
        offset += 4
        entries = []
        for _ in range(num):
            key, size = struct.unpack_from("<QI", data, offset)
            offset += 12
            fmt = None
            if size:
                fmt, = struct.unpack_from("<I", data, offset)
                offset += 4 + size
            entries.append((key, fmt, size))
        variants.append(sorted(entries))
    if offset != len(data):
        raise ValueError("Truncated or trailing shader cache data")
    return variants


def inventory(home: Path):
    return {f.relative_to(home).as_posix(): (read_layout(f.read_bytes()), f.stat().st_mtime_ns)
            for f in home.rglob("*.cache") if "shader_cache" in f.parts}


def check_pixels(samples, tiles, batches, repeats):
    if len(samples) != batches * repeats:
        raise ValueError("Missing frame samples")
    for frame, sample in enumerate(samples):
        if len(sample["pixels"]) != tiles or sample["draw_us"] < 0:
            raise ValueError("Incomplete frame")
        for tile, color in enumerate(sample["pixels"]):
            n = frame // repeats * tiles + tile
            expected = ((n * 17 + 11) % 251, (n * 23 + 37) % 253, (n * 67 + 53) % 249, 255)
            pixel = tuple(bytes.fromhex(color))
            if len(pixel) != 4 or any(abs(a - b) > 1 for a, b in zip(pixel, expected)):
                raise ValueError(f"Unexpected color at frame {frame}, tile {tile}: {pixel} vs {expected}")


def launch(editor, root, setting, tiles, batches, repeats, threads, timeout=120):
    env = os.environ.copy()
    home = root / "home"
    home.mkdir(exist_ok=True)
    for key in ("APPDATA", "LOCALAPPDATA", "HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
        env[key] = str(home)
    project = root / "project"
    project.mkdir(exist_ok=True)
    shutil.copyfile(HERE / "driver.gd", project / "driver.gd")
    config = CONFIG
    if setting in ("on", "off", "disabled"):
        value = "false" if setting == "off" else "true"
        config += f"shader_compiler/shader_cache/async_write_gles3={value}\n"
    if setting == "disabled":
        config += "shader_compiler/shader_cache/enabled=false\n"
    (project / "project.godot").write_text(config, encoding="utf8")
    args = [editor, "--path", project, "--audio-driver", "Dummy", "--position", "-12000,-12000",
            "--resolution", "320x160", "--rendering-method", "gl_compatibility", "--disable-vsync",
            "--render-thread", threads, "--quit-after", "600", "--script", "res://driver.gd",
            "--", str(tiles), str(batches), str(repeats)]
    start = time.perf_counter()
    proc = subprocess.run(args, cwd=project, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                          timeout=timeout)
    elapsed = round((time.perf_counter() - start) * 1000, 2)
    lines = proc.stdout.splitlines()
    payloads = [s.removeprefix("CACHE_RESULT ") for s in lines if s.startswith("CACHE_RESULT ")]
    issues = [line for line in lines if "ERROR:" in line or "WARNING:" in line]
    if threads == "separate":
        issues = [line for line in issues if "WARNING: The separate rendering thread feature is experimental." not in line]
    if proc.returncode or len(payloads) != 1 or issues:
        raise RuntimeError(f"Failed with exit code {proc.returncode}\n{proc.stdout[-2000:]}")
    result = json.loads(payloads[0])
    if setting == "default" and not result["registered"]:
        raise ValueError("Candidate is missing the GLES3 cache patch")
    if result["async"] != (setting in ("on", "disabled")):
        raise ValueError("Unexpected project setting")
    check_pixels(result["samples"], tiles, batches, repeats)
    files = inventory(home)
    if setting == "disabled":
        if files:
            raise ValueError("Cache disabled but files were written")
    elif sum("/CanvasShaderGLES3/" in name for name in files) < tiles * batches:
        raise ValueError("Missing canvas binaries. This check requires a driver with program binary support.")
    samples = result["samples"]
    record = {"mode": setting, "cache_files": len(files), "elapsed_ms": elapsed,
              "draw_ms": [s["draw_us"] / 1000 for s in samples],
              "setup_draw_ms": [s["setup_draw_us"] / 1000 for s in samples]}
    return record, files, [s["pixels"] for s in samples]


def compare_pair(root, left, right, args):
    first = launch(left[0], root, left[1], args.tiles, args.batches, args.repeats, args.threads)
    second = launch(right[0], root, right[1], args.tiles, args.batches, args.repeats, args.threads)
    if first[1] != second[1]:
        changed = sorted(k for k in set(first[1]) | set(second[1]) if first[1].get(k) != second[1].get(k))
        raise ValueError(f"Cache unexpectedly changed on reuse: {len(changed)} files")
    if first[2] != second[2]:
        raise ValueError("Reopening changed the pixels")
    return first[0], second[0], first[2]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stock", required=True, type=Path)
    cli.add_argument("--candidate", required=True, type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--tiles", type=int, default=8)
    cli.add_argument("--batches", type=int, default=2)
    cli.add_argument("--repeats", type=int, default=2)
    cli.add_argument("--runs", type=int, default=3)
    cli.add_argument("--threads", choices=["safe", "separate"], default="safe")
    args = cli.parse_args()
    if not 1 <= args.tiles <= 64 or min(args.batches, args.repeats, args.runs) < 1:
        cli.error("Choose 1–64 tiles and positive batch, repeat and run counts.")
    stock, candidate = args.stock.resolve(strict=True), args.candidate.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        for setting in ("default", "off", "disabled"):
            root = Path(tmp) / setting
            root.mkdir()
            report, _, _ = launch(candidate, root, setting, args.tiles, 1, 1, args.threads)
            print(setting, report["cache_files"], "files")
    rows = []
    expected = None
    for i in range(args.runs):
        pair = [(stock, "stock"), (candidate, "on")]
        if i % 2:
            pair.reverse()
        for order in (pair, pair[::-1]):
            with tempfile.TemporaryDirectory() as tmp:
                cold, warm, pixels = compare_pair(Path(tmp), *order, args)
                if expected is None:
                    expected = pixels
                if pixels != expected:
                    raise ValueError("Different pixels across independent runs")
                rows.append({"run": i + 1, "cold": cold, "warm": warm})
                (args.out / "runs.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf8")
    for phase in ("cold", "warm"):
        for mode in ("stock", "on"):
            group = [r[phase] for r in rows if r[phase]["mode"] == mode]
            worst = [max(r["draw_ms"]) for r in group]
            setup = [max(r["setup_draw_ms"]) for r in group]
            elapsed = [r["elapsed_ms"] for r in group]
            print(phase, mode, len(group), "median of worst draw, setup + draw, process (ms)",
                  *(round(statistics.median(metric), 3) for metric in (worst, setup, elapsed)))


if __name__ == "__main__":
    main()
