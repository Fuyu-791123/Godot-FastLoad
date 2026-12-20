# Optional GLES3 program cache writer

Godot's Compatibility renderer can save linked GL program binaries for reuse. On a cache miss, the first draw can include opening and writing a file. The [GLES3 patch](../patches/gles3-cache.patch) moves eligible file writes to a single low-priority thread. Compilation, linking, extraction of GL binaries, cache lookup and all GL calls stay on the render thread. This targets the CPU time spent waiting on storage. Results depend on the filesystem and driver.

## Enable or revert

Use an independent checkout of the [pinned 4.7.2 source](https://github.com/godotengine/godot/tree/ed1daf0bf001b61586d9930840f2f1394092c079). Follow the [build instructions](../README.md#build-a-candidate) with one of these variants. Use a new checkout for each variant.

```sh
python tools/apply.py ../godot-gl --variant gles3 --apply
python tools/apply.py ../godot-combined --variant fast-gles3 --apply
```

The first command applies just the GL change. The second also includes the two GDScript changes. The default `fast` variant remains script-only. The new setting is off by default. Add it under the existing rendering section of a test project and restart the application.

```ini
[rendering]
shader_compiler/shader_cache/async_write_gles3=true
```

Keep the normal shader cache enabled. Use a threaded build of the Compatibility renderer on a platform with GL program binary support. The editor UI, Web builds and builds without threads keep their usual behavior. Running a project with an editor executable can exercise the new path. For an exported application, rebuild its export template too.

To return to synchronous writes, remove the option or set it to `false` and restart. Keep an unmodified engine available for comparison. To reverse the source change on a checkout with no overlapping edits, use `git -C ../godot-gl apply --reverse /path/to/gles3-cache.patch`.

## Why wait until the end of a frame?

Submitting work as soon as each program becomes available can stall the next file open on the rendering thread. Checking file existence can incur the same wait. The queue collects snapshots while drawing. `RasterizerGLES3::end_frame` releases that batch to the writer. Earlier batches can still overlap a later frame.

- One renderer produces snapshots. The worker owns no rendering resources. It keeps each job in the queue until the file closes. New reads of that path can use the most recent complete in-memory copy during this interval.
- The writer preserves the existing GLSC v3 layout. Only the file destination differs during serialization. Cache keys, shader source, GL operations and the binary format of the driver stay the same.
- The queue includes in-flight jobs. Its limits are **16 files, 1 MiB per file and 2 MiB of total payload**. Thread stack, allocator overhead, metadata and the temporary buffer for a GL program are additional costs. A larger program or a full queue uses the original synchronous save. When a previous save to the same path is pending, this fallback flushes in order.
- A single thread starts lazily on the first eligible write and waits when idle. Normal renderer shutdown drains the queue. Slow storage can lengthen shutdown. The patch adds no crash durability guarantee or synchronization across processes. A terminated application can lose cached work.
- No project resources are bundled. GL binaries belong to a particular device and driver. Generate your own local cache and keep it private.

## Reproduce the checks

Use Python 3.10 or newer, a graphical desktop, a real GL context and two editor executables from the same revision. The runner uses a small off-screen window and temporary projects. Set `--out` to a new directory. A headless renderer will not exercise the GL path.

```sh
python -m unittest discover -s tests
python compat/gl_cache/run.py --stock /path/to/stock --candidate /path/to/gl --runs 7 --out out/gl
python compat/gl_cache/run.py --stock /path/to/stock --candidate /path/to/gl --threads separate --tiles 24 --batches 1 --repeats 3 --runs 1 --out out/gl-separate
```

Each pair uses a new application data directory. One process draws generated color swatches with distinct shader programs. A second process reuses the first process's cache with the other engine. The driver reverses the direction, alternates order between runs and verifies the expected pixels, program containers and unchanged file modification times on reuse. It also exercises the default setting, explicitly disabled asynchronous writes and disabled disk caching. The optional separate render thread is experimental in this Godot version. The runner accepts its specific startup warning and reports other errors and warnings.

`runs.json` contains timings and file counts. The draw metric spans the pre-draw and post-draw signals on the CPU. The setup metric also includes creation of the test nodes and shaders. Both exclude the subsequent pixel readback. Process time includes startup, readback and shutdown. A fresh application cache does not clear system or driver caches. The test cannot predict game loading times or Android performance.

## Sample measurements

The [raw synthetic samples](gl-samples.json) come from the first GL command above, using an upstream Windows x86-64 editor and the standalone `gles3` editor compiled with the same MSVC options. Each table row contains seven processes. A process draws two batches of eight swatches, recreating each batch once, for four measured frames. The first two time columns report the median of each process's slowest measured frame. Total time is the median of whole process durations.

| Application cache | Engine | Draw interval (ms) | Setup and draw (ms) | Process (ms) |
| --- | --- | ---: | ---: | ---: |
| Empty | Upstream | 11.512 | 12.325 | 850.82 |
| Empty | Writer enabled | 9.850 | 10.621 | 812.67 |
| Reused | Upstream | 4.675 | 5.699 | 822.97 |
| Reused | Writer enabled | 4.971 | 5.722 | 776.16 |

The median worst draw improved with an empty application cache. With an existing cache it increased by about 0.3 ms. Both directions reused all 20 containers without rewriting them. Startup and driver variability can dominate this small test. Time your own cold frames, warm frames and shutdown before opting in.

A separate Windows run exercised the experimental render thread and 24 swatches. A release-template check used 32 generated programs and compared the rendered pixels and cache files in both directions for the standalone and combined variants. The combined build also compiled as an Android native library for `arm64` and `arm32` with NDK 29. These were compilation checks only. Device behavior, graphics drivers and production export integration remain unverified.
