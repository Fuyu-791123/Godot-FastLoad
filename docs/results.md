# Measurements and checks

[Source revision](https://github.com/godotengine/godot/tree/ed1daf0bf001b61586d9930840f2f1394092c079) · [720 synthetic samples](samples.csv) · [Generator](../benchmark/run.py) · [Timed section](../benchmark/driver.gd)

## Cold time reduction

Each cell below summarizes eight scenarios. For every scenario we took the median of five fresh processes per engine, then computed `100 * (1 - candidate / stock)`. The table gives the median of the eight percentage reductions. The last column reports their full range for the combined candidate. Larger positive values mean less time in the cold section.

| Format | Load strategy | Cache patch | Combined | Combined range |
| --- | --- | ---: | ---: | ---: |
| Exported tokens | Individual | 38.72% | 40.97% | 30.75–46.96% |
| Exported tokens | Group | 26.30% | 26.33% | 17.31–36.95% |
| Exported text | Individual | 25.71% | 25.72% | 20.52–39.54% |
| Exported text | Group | 16.89% | 18.12% | 11.77–27.19% |
| Editor source | Individual | 24.53% | 24.96% | 19.96–29.56% |
| Editor source | Group | 12.79% | 13.29% | 9.33–18.10% |

For example, 100 independent tokenized scripts took 60.165 ms on stock and 31.910 ms with both patches in the individual strategy. With 100 larger scripts loaded as one group, the corresponding figures were 269.409 ms and 222.773 ms. The strategies perform different work. Compare engines within one strategy.

The combined patch had lower median cold time than stock in 48 of 48 scenarios. The cache patch alone was faster than the combined variant in 12. The largest such gap was 25.404 ms versus 26.587 ms for 100 independent text-exported scripts loaded individually. Sampled process memory changed by about −0.6% to +1.5% across cells. The polling interval misses short peaks. There is no established memory saving. Instantiation and warm lookups varied in both directions.

## Method

- One Windows x86-64 machine with an AMD Ryzen 9 8945HX, MSVC, Windows SDK 10.0.26100.0 and the upstream revision above. Windows builds used the options in the [README](../README.md#build-a-candidate). Editor builds included upstream tests. A linker map was also requested for the editors and patched Windows templates. The exporter was a stock Godot 4.7.2 editor.
- `stock` is an unmodified source build. `cache` uses `fast-load.patch`. `both` adds `parser-stack.patch`. No tracing was enabled in the timing builds.
- Each shape has 30 or 100 generated members. The four shapes use separate scripts, a shared preloaded script, a shared base class, or 32 additional typed function bodies per member. Each format has 240 trials across three engines, two strategies and five repetitions. Engine and strategy order vary across repetitions. Runs in different formats were collected separately.
- Each trial starts a new headless process. Individual trials load members in order and retain each script. Group trials load a script containing a constant array of preloads, then collect its members. The cold clock starts after startup and path generation. The driver checks script identity, instantiates the members, verifies their sum, and checks warm identity. The filesystem cache was not flushed.
- `cold_us` includes the loop or wrapper load and collection. `max_sync_us` measures the longest single load call. `instantiate_us` includes instance creation and evaluation. `warm_us` covers repeated lookups. `wrapper_after_us` reports an additional wrapper lookup after the warm phase. `static_peak` can be unavailable in release builds. `sampled_rss_bytes` is the largest observation from polling the child about every 10 ms. Timings are in microseconds. The CSV contains the numeric measurements and scenario labels used here.
- These are small, generated headless workloads. Single-machine timings and five trials per cell do not establish frame rate, total startup time, device performance or a general speedup.

## Reproduce

Use Python 3.10+ with standard library modules. Install `psutil` if using `--sample-rss`. Each output folder must be new. Run the following from this repository. Replace the paths and keep the build settings identical between variants. Remove the `cache` arguments if comparing just two engines.

```sh
python benchmark/run.py --format source --engine stock=/path/to/stock-editor --engine cache=/path/to/cache-editor --engine both=/path/to/fast-editor --counts 30 100 --shapes independent diamond inheritance body --body-size 32 --runs 5 --sample-rss --out out/source
python benchmark/run.py --format text --editor /path/to/export-editor --engine stock=/path/to/stock-template.exe --engine cache=/path/to/cache-template.exe --engine both=/path/to/fast-template.exe --counts 30 100 --shapes independent diamond inheritance body --body-size 32 --runs 5 --sample-rss --out out/text
python benchmark/run.py --format tokens --editor /path/to/export-editor --engine stock=/path/to/stock-template.exe --engine cache=/path/to/cache-template.exe --engine both=/path/to/fast-template.exe --counts 30 100 --shapes independent diamond inheritance body --body-size 32 --runs 5 --sample-rss --out out/tokens
python tools/compare.py out/source/results.csv out/text/results.csv out/tokens/results.csv --details
python tools/compare.py docs/samples.csv --candidate cache
```

The pack generator uses the Windows Desktop x86-64 preset and writes the PCK beside a copy of each template. Use self-contained templates. The source benchmark uses editor executables directly.

## Compatibility

```sh
python compat/run_checks.py --format source --editor /path/to/export-editor --engine stock=/path/to/stock-editor --engine both=/path/to/fast-editor --out out/check-source
python compat/run_checks.py --format text --editor /path/to/export-editor --engine stock=/path/to/stock-template.exe --engine both=/path/to/fast-template.exe --out out/check-text
python compat/run_checks.py --format tokens --editor /path/to/export-editor --engine stock=/path/to/stock-template.exe --engine both=/path/to/fast-template.exe --out out/check-tokens
```

The [generated checks](../compat/run_checks.py) passed for all three builds in all three formats. We ran direct, base-first, bundle-first and threaded loading, plus a source-only process that deliberately introduces two invalid files and verifies recovery. Across 39 processes there were 870 checks. Recovery logs intentionally contain the two rejected loads. The runner checks for the expected diagnostics and both successful retries.

For upstream tests, build the editor with `tests=yes`. Run from the Godot source root with each editor.

```sh
/path/to/editor --headless --test "--test-case=*GDScript*" --no-colors=true
/path/to/editor --headless --test "--test-case=Script compilation and runtime" --no-colors=true
/path/to/editor --headless --test "--test-case=Script compilation and runtime" --use-binary-tokens --no-colors=true
```

| Upstream selection | Stock, cache and combined |
| --- | --- |
| GDScript name filter | 3 cases, 57/57 assertions |
| Text compilation and runtime | 498/498 assertions |
| Binary-token compilation and runtime | **Fails** with 490/497 assertions |

All three builds emitted identical diagnostics for these selections. In binary mode six fixtures failed and the aggregate check added a seventh failure. The fixtures were `analyzer/errors/match.gd`, `parser/errors/unexpected_token_in_class_body.gd` and the four `parser/warnings/empty_file*.norun.gd` variants. The published counts preserve those failures. The subset above does not cover the entire engine test suite.

## Android build scope

The combined patch compiled as a native Android release library for `arm64` and `arm32` with NDK 29.0.14206865. The ELF architecture, shared object name and load segments were inspected. This covers compilation only. No APK, install, device timing or runtime compatibility result is implied.

```sh
scons platform=android target=template_release arch=arm64 generate_android_binaries=no debug_symbols=no lto=none disable_path_overrides=yes
scons platform=android target=template_release arch=arm32 generate_android_binaries=no debug_symbols=no lto=none disable_path_overrides=yes
```
