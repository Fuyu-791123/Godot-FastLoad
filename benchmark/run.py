"""Generate and compare independent Godot load benchmarks. Python 3.10+."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
PROJECT = """config_version=5

[application]
config/name="Standalone Script Benchmark"
run/main_scene="res://main.tscn"
config/features=PackedStringArray("4.7", "GL Compatibility")

[rendering]
renderer/rendering_method="gl_compatibility"
"""
SCENE = """[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://driver.gd" id="1"]

[node name="Bench" type="Node"]
script = ExtResource("1")
"""
PRESET = """[preset.0]

name="Bench"
platform="Windows Desktop"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path=""
script_export_mode={mode}

[preset.0.options]

binary_format/architecture="x86_64"
"""
SHAPES = ('independent', 'diamond', 'inheritance', 'body')
METRICS = ('cold_us', 'max_sync_us', 'instantiate_us', 'warm_us', 'wrapper_after_us', 'static_peak', 'sampled_rss_bytes')


def generate(root, count, shape, body_size):
    root.mkdir(parents=True, exist_ok=False)
    (root/'members').mkdir()
    (root/'project.godot').write_text(PROJECT, encoding='utf-8')
    (root/'main.tscn').write_text(SCENE, encoding='utf-8')
    shutil.copyfile(HERE/'driver.gd', root/'driver.gd')
    if shape in ('diamond', 'inheritance'):
        (root/'shared.gd').write_text(
            "extends RefCounted\n\nstatic func offset() -> int:\n\treturn 7\n", encoding='utf-8')
    members = []
    for i in range(count):
        header, offset = 'extends RefCounted', '7'
        if shape == 'diamond':
            header += '\nconst Shared = preload("res://shared.gd")'
            offset = 'Shared.offset()'
        elif shape == 'inheritance':
            header, offset = 'extends "res://shared.gd"', 'offset()'
        code = header + f'\n\nfunc evaluate() -> int:\n\treturn {i} + {offset}\n'
        if shape == 'body':
            for k in range(body_size):
                code += (f'\nfunc helper_{k}(arg: int) -> int:\n'
                         f'\tvar acc := arg + {k}\n\tfor step in 4:\n\t\tacc += step * arg\n\treturn acc\n')
        (root/f'members/m{i}.gd').write_text(code, encoding='utf-8')
        members.append(f'\tpreload("res://members/m{i}.gd")')
    (root/'bundle.gd').write_text(
        'extends RefCounted\nconst MEMBERS = [\n' + ',\n'.join(members) + '\n]\n', encoding='utf-8')
    return {
        'member_bytes': sum(p.stat().st_size for p in (root/'members').glob('*.gd')),
        'shared_bytes': (root/'shared.gd').stat().st_size if (root/'shared.gd').exists() else 0,
        'wrapper_bytes': (root/'bundle.gd').stat().st_size
    }


def run(cmd, cwd, home, log, timeout=120, sample=None, expected_errors=0):
    home.mkdir(exist_ok=True, parents=True)
    env = os.environ.copy()
    for var in ('APPDATA', 'LOCALAPPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
        env[var] = str(home)
    start = time.monotonic()
    with log.open('wb') as sink:
        with subprocess.Popen(cmd, cwd=cwd, env=env, stdout=sink, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
            try:
                if sample is None:
                    proc.wait(timeout=timeout)
                else:
                    import psutil
                    child = psutil.Process(proc.pid)
                    while proc.poll() is None:
                        if time.monotonic() - start > timeout:
                            raise subprocess.TimeoutExpired(cmd, timeout)
                        try:
                            sample.append(child.memory_info().rss)
                        except psutil.NoSuchProcess:
                            break
                        time.sleep(0.01)
                    proc.wait(timeout=max(1, timeout - (time.monotonic() - start)))
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                raise
    elapsed = round((time.monotonic()-start)*1000, 2)
    output = log.read_text(encoding='utf-8', errors='replace')
    if (proc.returncode or output.count('ERROR:') != expected_errors or
            'ObjectDB instances were leaked' in output or 'still in use at exit' in output):
        raise RuntimeError(f'Process exited with {proc.returncode}. See {log.name}\n{output[-700:]}')
    return output, elapsed


def engine_pair(text):
    parts = text.split('=', 1)
    if (len(parts) != 2 or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]*', parts[0])
            or re.fullmatch(r'(?i)con|prn|aux|nul|com[0-9]|lpt[0-9]', parts[0])):
        raise argparse.ArgumentTypeError('Use label=path with a simple alphanumeric label.')
    path = Path(parts[1]).resolve()
    if not path.is_file():
        raise argparse.ArgumentTypeError(f'Engine executable does not exist: {path}')
    return parts[0], path


def copy_runner(exe, dest):
    # A normal Windows template looks for the adjacent pack under its own name.
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / ('bench' + exe.suffix)
    if not target.exists():
        shutil.copy2(exe, target)
    return target


def summary(rows, out):
    keys = ('format', 'shape', 'count', 'engine', 'strategy')
    stats = []
    for group in sorted({tuple(r[k] for k in keys) for r in rows}):
        subset = [r for r in rows if tuple(r[k] for k in keys) == group]
        item = dict(zip(keys, group))
        item['runs'] = len(subset)
        for metric in METRICS:
            values = [r[metric] for r in subset if r[metric] != 'N/A']
            for name, func in [('median', statistics.median), ('min', min), ('max', max)]:
                item[metric + '_' + name] = func(values) if values else 'N/A'
        stats.append(item)
    if stats:
        with out.open('w', newline='', encoding='utf-8') as file:
            writer = csv.DictWriter(file, fieldnames=list(stats[0]))
            writer.writeheader()
            writer.writerows(stats)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--engine', required=True, type=engine_pair, action='append')
    cli.add_argument('--editor', type=Path, help='Editor executable to export test packs')
    cli.add_argument('--format', choices=['source','text','tokens'], default='source')
    cli.add_argument('--runs', type=int, default=5)
    cli.add_argument('--counts', type=int, nargs='+', default=[30, 100])
    cli.add_argument('--shapes', nargs='+', choices=SHAPES, default=list(SHAPES[:3]))
    cli.add_argument('--body-size', type=int, default=32)
    cli.add_argument('--sample-rss', action='store_true', help='Approximate process high water mark (requires psutil)')
    cli.add_argument('--out', type=Path, required=True, help='New directory to receive logs and CSV files')
    args = cli.parse_args()
    if args.sample_rss:
        try:
            import psutil
        except ImportError:
            cli.error('Install psutil to use --sample-rss.')
    if args.runs <= 0 or min(args.counts) <= 0 or max(args.counts) > 10000 or args.body_size < 0:
        cli.error('Use 1-10000 entries, at least one run and a non-negative body size.')
    if len({label.casefold() for label, _ in args.engine}) != len(args.engine):
        cli.error('Each engine needs a unique label.')
    if len(set(args.counts)) != len(args.counts) or len(set(args.shapes)) != len(args.shapes):
        cli.error('Provide each count and shape only once.')
    exported = args.format != 'source'
    if exported and not args.editor:
        cli.error('--editor is required when testing a template.')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    failures = []
    writer = None
    with tempfile.TemporaryDirectory(prefix='gds-bench-') as tmp, (out/'results.csv').open('w', newline='', encoding='utf-8') as csvfile:
        work = Path(tmp)
        for count in args.counts:
            for shape in args.shapes:
                key = f'{shape}-{count}'
                project = work/key
                sizes = generate(project, count, shape, args.body_size)
                pack = work/(key+'.pck')
                if exported:
                    (project/'export_presets.cfg').write_text(PRESET.format(mode=2 if args.format == 'tokens' else 0), encoding='utf-8')
                    editor = str(args.editor.resolve(strict=True))
                    run([editor, '--headless', '--path', str(project), '--import'], work, work/'editor', out/(key+'-import.log'), 300)
                    run([editor, '--headless', '--path', str(project), '--export-pack', 'Bench', str(pack)], work, work/'editor', out/(key+'-export.log'), 300)
                    for label, engine in args.engine:
                        path = copy_runner(engine, work/'runners'/label)
                        shutil.copyfile(pack, path.with_suffix('.pck'))
                for rep in range(args.runs):
                    pairs = list(args.engine)
                    if rep % 2:
                        pairs.reverse()
                    for ix, strategy in enumerate((['individual', 'group'] if rep % 2 == 0 else ['group','individual'])):
                        for label, engine in (pairs if ix == 0 else reversed(pairs)):
                            tag = f'{key}-{label}-{rep+1}-{strategy}'
                            runner = work/'runners'/label
                            cmd = [str(copy_runner(engine, runner)), '--headless'] if exported else [str(engine), '--headless', '--path', str(project)]
                            cmd += ['--', shape, str(count), strategy]
                            try:
                                sample = [] if args.sample_rss else None
                                output, wall = run(cmd, runner if exported else work, work/('profile-'+tag), out/(tag+'.log'), sample=sample)
                                payloads = [json.loads(s[6:]) for s in output.splitlines() if s.startswith('BENCH ')]
                                if len(payloads) != 1:
                                    raise ValueError('No unique benchmark result.')
                                r = payloads[0]
                                if (r['shape'],r['count'],r['strategy'],r['checksum']) != (shape,count,strategy,count*(count-1)//2+7*count):
                                    raise ValueError('Result identity mismatch.')
                            except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
                                failures.append({'case': tag, 'error': str(exc)})
                                (out/'failures.json').write_text(json.dumps(failures,indent=2),encoding='utf-8')
                                print(tag, exc, file=sys.stderr)
                                if not rows or len(failures) >= 3:
                                    return 1
                                continue
                            for name in ('static_start','static_loaded','static_peak'):
                                if r[name] <= 0:
                                    r[name] = 'N/A'
                            r.update(engine=label, format=args.format, iteration=rep+1, wall_ms=wall,
                                     sampled_rss_bytes=max(sample) if sample else 'N/A',
                                     pack_bytes=pack.stat().st_size if exported else 'N/A', **sizes)
                            if writer is None:
                                writer = csv.DictWriter(csvfile,fieldnames=list(r))
                                writer.writeheader()
                            rows.append(r)
                            writer.writerow(r)
                            csvfile.flush()
                summary(rows,out/'summary.csv')
                print(key, 'complete',len(rows),'samples',flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
