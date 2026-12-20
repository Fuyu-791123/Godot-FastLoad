# Godot FastLoad

[简体中文](README.zh-CN.md) · [How the patches work](docs/architecture.md) · [Measurements and limitations](docs/results.md) · [Optional OpenGL cache writer](docs/gl-cache.md)

An experimental set of source patches for **Godot 4.7.2-stable**. The goal is to reduce the time spent reading and parsing GDScript on first use. The repository includes a dependency scanner, an optional tracing build, and reproducible benchmarks that generate their own projects. There is no runtime plug-in to install.

The largest measured reduction was in individually loaded scripts in a synthetic Windows release export with binary tokens. The median across eight scenarios was **41.0% less time inside the first set of loads**. That figure excludes process startup, instantiation, rendering and other assets. Test your own workload before adopting a custom build.

## Inspect a project without rebuilding Godot

From this directory, use Python 3.10 or newer. The scanner reads source files without running scripts.

```sh
python tools/analyze_dependencies.py /path/to/project res://main.gd --out graph.json
python tools/compare.py docs/samples.csv
python -m unittest discover -s tests
```

The graph reports reachable scripts, cycles, missing paths and the scripts reachable only through each direct dependency. Use `--strict` to omit guesses based on global class identifiers. Treat paths and graph outputs as private project data. See [interpretation and tracing](docs/architecture.md#finding-expensive-branches).

## Build a candidate

Use a separate checkout for the experiment. The helper checks the exact [upstream revision](https://github.com/godotengine/godot/tree/ed1daf0bf001b61586d9930840f2f1394092c079), working tree and patch applicability. The first invocation only checks. The second modifies the Godot checkout.

```sh
git clone --branch 4.7.2-stable --single-branch --depth 1 https://github.com/godotengine/godot.git ../godot-fast
python tools/apply.py ../godot-fast
python tools/apply.py ../godot-fast --apply
```

Build Godot using the normal [source compilation instructions](https://docs.godotengine.org/en/stable/engine_details/development/compiling/index.html). A Windows x86-64 example from the patched checkout follows. Use a second, unmodified checkout and the same compiler and settings for a baseline.

```sh
scons platform=windows target=editor arch=x86_64 tests=yes d3d12=no accesskit=no angle=no debug_symbols=no lto=none
scons platform=windows target=template_release arch=x86_64 d3d12=no accesskit=no angle=no debug_symbols=no lto=none disable_path_overrides=yes
```

| `--variant` | Patches | Use |
| --- | --- | --- |
| `fast` (default) | [cache](patches/fast-load.patch) and [parser](patches/parser-stack.patch) | Combined candidate |
| `cache` | `fast-load.patch` | Isolate duplicate reads and parses |
| `parser` | `parser-stack.patch` | Isolate parser stack and token changes |
| `trace` | [trace.patch](patches/trace.patch) | Independent instrumentation on unmodified upstream |
| `gles3` | [GLES3 cache writer](patches/gles3-cache.patch) | Standalone, opt-in OpenGL program cache writes |
| `fast-gles3` | `fast` and `gles3` | Evaluate both changes in the same checkout |

Use a clean checkout for each variant. The trace patch is independent. Keep a stock engine available for comparison and rollback. No prebuilt executables, export templates or signing material are distributed here.

## Test OpenGL cache writes

The optional GLES3 patch lets the Compatibility renderer queue program binaries for disk writes after drawing a frame. This can help when creating files blocks rendering. It leaves compilation, linking and GL calls on the render thread. The default `fast` patch set is unchanged.

Apply `--variant gles3` or `--variant fast-gles3`, rebuild the engine and enable `rendering/shader_compiler/shader_cache/async_write_gles3` in a test project. It defaults to off. See [queue limits, cross-reading tests and trade-offs](docs/gl-cache.md) before enabling it.

## Try the benchmark

Run these commands from this repository. Substitute your own two **editor** executables. Use a new output directory for each run.

```sh
python compat/run_checks.py --format source --editor /path/to/stock --engine stock=/path/to/stock --engine both=/path/to/fast --out out/checks
python benchmark/run.py --format source --engine stock=/path/to/stock --engine both=/path/to/fast --counts 30 --shapes diamond --runs 3 --out out/quick
python tools/compare.py out/quick/results.csv --details
```

For Windows release templates, use `--format tokens` or `--format text`, provide an editor with `--editor` and pass the two template executables as `--engine`. [Full commands and results](docs/results.md) include all 720 timed trials, compatibility checks, the six upstream binary-mode fixture failures seen in both builds, and the limits of the Android build checks.

## License

Original code and documentation are under the [MIT license](LICENSE). The patches include Godot source context. Retain the [upstream Godot license](GODOT-LICENSE.txt) and applicable third-party notices when distributing a build. This is an independent experiment.
