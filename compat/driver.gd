extends Node

var passed := 0
var issues := []
var held := []

func check(value: bool, name: String):
	if value:
		passed += 1
	else:
		issues.append(name)

func _ready() -> void:
	var kind := OS.get_cmdline_user_args()[0]
	var path := "res://member.gd"
	check(not ResourceLoader.has_cached(path), "unexpected warm member")
	if kind == "async":
		check(ResourceLoader.load_threaded_request(path) == OK, "worker request")
		var timer := Time.get_ticks_msec()
		while ResourceLoader.load_threaded_get_status(path) == ResourceLoader.THREAD_LOAD_IN_PROGRESS:
			if Time.get_ticks_msec() - timer > 10000:
				push_error("Worker did not finish")
				get_tree().quit(5)
				return
			await get_tree().process_frame
		check(ResourceLoader.load_threaded_get_status(path) == ResourceLoader.THREAD_LOAD_LOADED, "worker status")
		held.append(ResourceLoader.load_threaded_get(path))
	elif kind == "inherited":
		held.append(load("res://bundle.gd"))
	elif kind == "base":
		held.append(load("res://base.gd"))
	elif kind == "direct":
		held.append(load(path))
	else:
		get_tree().quit(3)
		return
	var member = load(path)
	var bundle = load("res://bundle.gd")
	var base = load("res://base.gd")
	check(member is GDScript and member.can_instantiate(), "instantiate member")
	check(member.resource_path == path, "resource path")
	check(is_same(member, bundle.MEMBER), "diamond identity")
	check(is_same(base, bundle.OTHER.get_base_script()), "sibling identity")
	check(is_same(member.get_base_script(), base), "base identity")
	check(is_same(member, ResourceLoader.get_cached_ref(path)), "cached ref")
	check(is_same(member, load(path)), "warm lookup")
	if kind in ["async", "direct"]:
		check(is_same(held[0], member), "first object identity")
	var obj = member.new()
	check(obj.calculate(9) == 49, "nested class and constant")
	check(obj.get_script() == member, "instance script")
	check(base.get_global_name() == &"SyntheticFastLoadBase", "registered class")
	check(bundle.OTHER.new().calculate(2) == 22, "class name inheritance")
	check(bundle.inline_value() == 73, "static dispatch")
	check(member.initializations == 1, "single static initialization")
	check(obj.recur(4) == 4, "resolvable script cycle")
	var recursive = load("res://cycle_right.gd")
	check(recursive.new().bounce(5) == 5, "mutual calls")
	var node = load("res://embedded.tscn").instantiate()
	check(node.answer() == 83 and node.get_script().resource_path.contains("::"), "embedded script")
	node.free()
	var second = load("res://words.gd")
	check(second.text() == "南 · é ─ ☀", "UTF-8 string")
	var first = load("res://fresh.gd")
	check(first.value() == 11, "first load")
	var replacement = ResourceLoader.load("res://fresh.gd", "", ResourceLoader.CACHE_MODE_REPLACE)
	check(replacement.value() == 11, "reload from disk")
	check(replacement.reload(true) == OK and replacement.value() == 11, "explicit reload")
	var ignored = ResourceLoader.load("res://fresh.gd", "", ResourceLoader.CACHE_MODE_IGNORE)
	check(ignored.value() == 11, "cache ignore")
	if OS.has_feature("editor"):
		var hot = load("res://editable.gd")
		check(hot.value() == 12, "original file")
		var f := FileAccess.open("res://editable.gd", FileAccess.WRITE)
		f.store_string("extends RefCounted\nstatic func value():return 22\n")
		f.close()
		# ResourceFormatLoaderGDScript asks for a disk update in IGNORE mode.
		hot = ResourceLoader.load("res://editable.gd", "", ResourceLoader.CACHE_MODE_IGNORE)
		check(hot.value() == 22, "changed file")
		var script := GDScript.new()
		script.source_code = "extends RefCounted\nclass Nested:\n\tconst ANSWER = 8\n"
		check(script.reload() == OK and script.Nested.ANSWER == 8, "memory script")
	var result := {"mode":kind, "passed":passed, "issues":issues}
	print("COMPAT ", JSON.stringify(result))
	get_tree().quit(0 if issues.is_empty() else 2)
