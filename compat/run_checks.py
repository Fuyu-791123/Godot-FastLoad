"""Exercise lifecycle, identity and reload semantics on generated projects."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'benchmark'))
from run import PROJECT, SCENE, PRESET, copy_runner, engine_pair, run

FIXTURE = {
    "base.gd": """class_name SyntheticFastLoadBase
extends RefCounted
const OFFSET := 20
class Inner:
    const VALUE := 20
""",
    "member.gd": """extends "res://base.gd"
const Link = preload("res://cycle_left.gd")
static var initializations := 0
static func _static_init():
    initializations += 1
func calculate(n: int) -> int:
    return n + OFFSET + Inner.VALUE
func recur(n: int) -> int:
    return Link.new().bounce(n)
""",
    "other.gd": """extends SyntheticFastLoadBase
func calculate(n: int) -> int:
    return n + OFFSET
""",
    "cycle_left.gd": """class_name SyntheticFastLoadLeft
extends RefCounted
func bounce(n: int) -> int:
    if n <= 0: return 0
    return 1 + SyntheticFastLoadRight.new().bounce(n-1)
""",
    "cycle_right.gd": """class_name SyntheticFastLoadRight
extends RefCounted
func bounce(n: int) -> int:
    if n <= 0: return 0
    return 1 + SyntheticFastLoadLeft.new().bounce(n-1)
""",
    "bundle.gd": """extends RefCounted
const MEMBER = preload("res://member.gd")
const OTHER = preload("res://other.gd")
static func inline_value() -> int:
    return MEMBER.new().calculate(33)
""",
    "words.gd": 'extends RefCounted\nstatic func text(): return "南 · é ─ ☀"\n',
    "fresh.gd": 'extends RefCounted\nstatic func value(): return 11\n',
    "editable.gd": 'extends RefCounted\nstatic func value(): return 12\n',
    "embedded.tscn": """[gd_scene load_steps=2 format=3]

[sub_resource type="GDScript" id="GDScript_1"]
script/source = "extends Node
func answer():return 83
"

[node name="Embedded" type="Node"]
script = SubResource("GDScript_1")
""",
    "project.godot": PROJECT,
    "main.tscn": SCENE,
}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--editor', type=Path, required=True)
    cli.add_argument('--engine', type=engine_pair, action='append', required=True)
    cli.add_argument('--format', choices=['source', 'text', 'tokens'], required=True)
    cli.add_argument('--out', type=Path, required=True)
    args = cli.parse_args()
    if len({label.casefold() for label, _ in args.engine}) != len(args.engine):
        cli.error('Choose unique labels.')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    editor = args.editor.resolve(strict=True)
    exported = args.format != 'source'
    results = {}
    with tempfile.TemporaryDirectory(prefix='gd-lifecycle-') as tmp:
        work = Path(tmp)
        project = work/'project'
        project.mkdir()
        for name, src in FIXTURE.items():
            (project/name).write_text(src, encoding='utf-8')
        shutil.copyfile(HERE/'driver.gd', project/'driver.gd')
        if exported:
            (project/'export_presets.cfg').write_text(PRESET.format(mode=2 if args.format=='tokens' else 0), encoding='utf-8')
        run([editor, '--headless', '--path', project, '--import'], work, work/'home', out/'import.log', 180)
        pack = work/'fixture.pck'
        if exported:
            run([editor, '--headless', '--path', project, '--export-pack','Bench',pack],
                work, work/'home', out/'export.log', 180)
        for label, exe in args.engine:
            if exported:
                app = copy_runner(exe, work/'bins'/label)
                shutil.copyfile(pack, app.with_suffix('.pck'))
                cmd = [app, '--headless']
            else:
                cmd = [exe, '--headless', '--path', project]
            for case in ['direct','base','inherited','async']:
                tag = label+'-'+case
                if not exported:
                    (project/'editable.gd').write_text(FIXTURE['editable.gd'], encoding='utf-8')
                stdout, _ = run([*cmd, '--', case], work, work/('profile-'+tag), out/(tag+'.log'), 60)
                records = [json.loads(s[7:]) for s in stdout.splitlines() if s.startswith('COMPAT ')]
                if len(records) != 1 or records[0]['issues'] or records[0]['passed'] < 20 or records[0]['mode'] != case:
                    raise RuntimeError('Incomplete checks: '+tag)
                results[tag] = records[0]
                print(tag, records[0]['passed'], flush=True)
            if not exported:
                tag = label + '-recovery'
                fresh = work / tag
                fresh.mkdir()
                (fresh / 'project.godot').write_text(PROJECT, encoding='utf-8')
                shutil.copyfile(HERE / 'recovery.gd', fresh / 'recovery.gd')
                stdout, _ = run([exe, '--headless', '--path', fresh, '--script', 'res://recovery.gd',
                                 '--', '--generated-recovery-test'],
                                work, work / ('profile-' + tag), out / (tag + '.log'), 60, expected_errors=4)
                # Each deliberate rejection produces a parser diagnostic and a loader error.
                for kind in ('parse', 'analysis'):
                    if stdout.count('RECOVERED ' + kind) != 1 or not any(
                            'Failed to load script' in line and 'broken_' + kind + '.gd' in line
                            for line in stdout.splitlines()):
                        raise RuntimeError('Unexpected failure/recovery diagnostics: ' + tag)
                if stdout.count('SCRIPT ERROR: Parse Error:') != 2:
                    raise RuntimeError('Unexpected parse diagnostics: ' + tag)
                results[tag] = {'mode': 'recovery', 'passed': 2, 'issues': []}
                print(tag, 2, flush=True)
    (out/'checks.json').write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
