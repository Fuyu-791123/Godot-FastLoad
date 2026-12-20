# What changes during a load

All paths below refer to [modules/gdscript at the pinned upstream revision](https://github.com/godotengine/godot/tree/ed1daf0bf001b61586d9930840f2f1394092c079/modules/gdscript). The three patches are ordinary Git diffs. The cache and parser changes can be tested independently.

## First use of a script

A request for a full script can first create a shallow script. That path reads the file into a script, requests a parser, and uses the syntax tree to create objects representing classes. A fresh parser may read the file again. Reloading the script to analyze and compile it uses a private parser. For a direct first load, the two parses can be very close together.

[fast-load.patch](../patches/fast-load.patch) changes two specific decisions.

1. When the loader just read an ordinary script and still needs a shallow parse, it can supply the in-memory text or token buffer for the first parser stage. The parser still computes the hash. The pointer is borrowed for that call only. A stand-alone parser request still uses the filesystem.
2. For a new direct full load with no existing script or parser entry and no disk-update request, the loader can build the class objects from the private reload tree. It creates these objects immediately after parsing and before analysis resolves dependencies. The compiler continues to work on its own tree. A later request from a dependency can still require a separate parser.

The shortcut targets ordinary `res://*.gd` files and their `.gdc` remaps. Embedded resources, remapped text files and project script templates recognized by the editor keep their previous path. A cached shallow script, an existing parser or an explicit disk refresh prevents the direct shortcut. The public `reload()` entry point keeps its existing behavior. The patch adds no permanent source cache or serialized format.

A script with many incoming dependencies can follow a different path from a direct load. Class registration, cyclic references, tool scripts, failure recovery and thread scheduling deserve particular attention. The included fixtures cover selected cases. Recheck custom loaders, editor integrations, concurrent requests and project-specific hot reload workflows before shipping.

## Parser work

[parser-stack.patch](../patches/parser-stack.patch) keeps the stack of nodes whose source ranges are being updated in a `LocalVector<Node *>`. Push and pop operations use the end of the vector. Node lifetime and child ownership stay with the parser. A very deep expression can retain more vector capacity until that parser is destroyed.

The parser moves the current token to the previous slot and passes tokens by reference where callers only read them. The binary tokenizer moves decoded tokens into its private array, then moves each consumed token out in order. This relies on the forward-only access pattern in the pinned version. Review lookahead and rewind behavior before porting the change.

## Finding expensive branches

```sh
python tools/analyze_dependencies.py /path/to/project res://scripts/main.gd res://ui/menu.gd --folder scripts --folder ui --out graph.json --edges edges.json
```

If an entry is outside those subtrees, omit the `--folder` flags to scan the whole project. Entry paths are project-relative. The scanner recognizes literal `preload` calls, path inheritance, and inheritance by indexed `class_name`. In default mode an unqualified class identifier is also a possible edge. Use `--strict` to exclude these guesses. Literal `load` calls, dynamic expressions, UIDs and other asset paths are counted separately. The tool does not resolve scene references, conditional execution, generated code or arbitrary expressions.

- `members` lists scripts reached by the selected edges. `shared` intersects the entry closures.
- `cycles` lists strongly connected components, including self-loops. `max_depth_nodes` counts components along the longest path after collapsing cycles.
- `branches` shows each direct dependency. `total` measures its subtree without returning through the entry. `exclusive` and `exclusive_bytes` remove just that direct edge and recompute reachability. A subtree can be large yet have no exclusive files when a sibling also loads it.
- `source_bytes` measures files on disk. It cannot predict compiled memory or milliseconds. Validate changes with the same input, cold and warm paths, and the first interaction after entry.

## Optional instrumentation

Use a separate **clean** engine checkout. The tracing patch targets unmodified upstream and changes some of the same files as the fast variant.

```sh
python tools/apply.py ../godot-trace --variant trace --apply
```

Build that engine, then set the environment variable `GDSCRIPT_LOAD_TRACE=1` **before launch**. This example uses a POSIX shell and a project that exits on its own. In PowerShell set `$env:GDSCRIPT_LOAD_TRACE = '1'` before running the executable. Capture stdout as UTF-8.

```sh
GDSCRIPT_LOAD_TRACE=1 /path/to/trace-editor --headless --path /path/to/fixture > trace.log
python tools/summarize_trace.py trace.log --out totals.json
```

Each outer instrumented request on a thread produces a tab-separated record containing `GDSCRIPT_LOAD`, elapsed microseconds, the escaped resource path and one or more `section=calls,self_us,inclusive_us` fields. Count-only hits report zero times. Each enclosing section includes its children. Sum **self** time to partition a root. Nested inclusive times overlap. Roots on different threads may also overlap, so their sum can exceed elapsed wall time.

The summarizer excludes paths, ignores unrelated log lines and rejects incomplete records, unknown sections and inconsistent totals. Raw traces and dependency reports contain project identifiers. Keep them local unless explicitly reviewed. Use uninstrumented builds for timing comparisons.
