# Godot FastLoad

[English](README.md) · [补丁设计与分析工具](docs/architecture.md) · [实测数据与限制](docs/results.md) · [可选的 OpenGL 缓存写入](docs/gl-cache.md)

这是针对 **Godot 4.7.2-stable** 的实验性源码补丁，目标是减少首次加载 GDScript 时重复读取和解析脚本的开销。项目附带纯 Python 依赖分析工具、可选的引擎追踪补丁，以及能自行生成测试工程的基准和兼容性测试。

在 Windows 合成项目里，以二进制脚本导出、逐个加载的方式测量，8 种场景的耗时降幅中位数为 **41.0%**。计时范围只包含第一轮脚本加载。进程启动、对象实例化、资源解码、渲染和玩家等到页面可操作的时间都要另测。

## 先找出入口加载了什么

使用 Python 3.10 或更高版本，在本仓库目录执行下列命令即可。依赖分析只读源码，无需启动游戏或编译引擎。

```sh
python tools/analyze_dependencies.py /path/to/project res://main.gd --out graph.json
python tools/compare.py docs/samples.csv
python -m unittest discover -s tests
```

如果入口引用了多个页面，它们可能又加载了相同的公共模块。查看 `exclusive_bytes` 可以估算移除一条直接依赖后，这个入口真正能少加载多少脚本源码。`--strict` 会排除通过全局类名猜测的引用。这里的字节数和文件数只能用于筛选，具体耗时还需实测。图文件和原始追踪日志会带上工程路径，分享前请检查。

## 应用补丁

使用一份独立的 [Godot 源码](https://github.com/godotengine/godot/tree/ed1daf0bf001b61586d9930840f2f1394092c079)。第一条 Python 命令仅检查版本、工作区状态和补丁能否应用。加上 `--apply` 后才会写入。

```sh
git clone --branch 4.7.2-stable --single-branch --depth 1 https://github.com/godotengine/godot.git ../godot-fast
python tools/apply.py ../godot-fast
python tools/apply.py ../godot-fast --apply
```

| 参数 | 作用 |
| --- | --- |
| `--variant fast` | 默认组合，应用下面两项优化 |
| `--variant cache` | 首次读取时复用刚取得的源码或令牌，在满足条件的完整加载中省去一次解析 |
| `--variant parser` | 复用解析栈空间，减少令牌复制 |
| `--variant trace` | 对原始引擎单独插入计时点。用另一份干净源码应用，运行前设置 `GDSCRIPT_LOAD_TRACE=1` |
| `--variant gles3` | 单独应用[可选的 OpenGL 缓存写入补丁](patches/gles3-cache.patch) |
| `--variant fast-gles3` | 同时应用 `fast` 和 `gles3` |

按 [Godot 源码编译说明](https://docs.godotengine.org/en/stable/engine_details/development/compiling/index.html) 准备工具链。在补丁所处的引擎目录里编译。下面给出 Windows x86-64 示例。保留一份相同编译参数的原版引擎作为对照。

```sh
scons platform=windows target=editor arch=x86_64 tests=yes d3d12=no accesskit=no angle=no debug_symbols=no lto=none
scons platform=windows target=template_release arch=x86_64 d3d12=no accesskit=no angle=no debug_symbols=no lto=none disable_path_overrides=yes
```

## 可选的 OpenGL 缓存写入

Compatibility 渲染器首次创建着色器缓存文件时，某些系统上可能出现磁盘等待。选用 `gles3` 或 `fast-gles3` 编译后，在测试工程的 `project.godot` 中启用下列设置。默认关闭，原先的 `fast` 组合保持不变。

```ini
[rendering]
shader_compiler/shader_cache/async_write_gles3=true
```

渲染线程仍负责 GL 调用、编译与链接。每帧结束才向低优先级线程提交已生成的缓存数据。排队上限为 16 份、总共 2 MiB，单份不超过 1 MiB。超限时沿用同步写入，同一路径需要等较早的写入完成。正常退出会等队列清空。冷启动、已有缓存和退出都要实测。详见[原版互读、像素检查与开销说明](docs/gl-cache.md)。

## 运行对照

回到本仓库，替换下方两份编辑器的路径。每次使用新的输出目录。

```sh
python compat/run_checks.py --format source --editor /path/to/stock --engine stock=/path/to/stock --engine both=/path/to/fast --out out/checks
python benchmark/run.py --format source --engine stock=/path/to/stock --engine both=/path/to/fast --counts 30 --shapes diamond --runs 3 --out out/quick
python tools/compare.py out/quick/results.csv --details
```

测 Windows 导出模板时改用 `--format tokens` 或 `--format text`，`--editor` 指向负责导出的编辑器，两个 `--engine` 指向发行模板。详见[完整命令和 720 条合成样本](docs/results.md)。兼容性测试覆盖循环引用、继承、资源身份、热重载、错误恢复和线程加载。上游二进制测试在原版和补丁版均有 6 个样例失败。Android 已验证两种架构的原生库编译，设备性能仍需独立验证。

## 许可

本项目原创代码及文档采用 [MIT 许可](LICENSE)。补丁包含 Godot 源码上下文。分发引擎时请保留 [Godot 原始许可](GODOT-LICENSE.txt) 和适用的第三方声明。本项目独立维护。
