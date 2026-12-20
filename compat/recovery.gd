extends SceneTree
# Used in a throwaway, writable source project by run_checks.py.
func _initialize():
	if not OS.get_cmdline_user_args().has("--generated-recovery-test"):
		quit(4)
		return
	for kind in ["parse", "analysis"]:
		var path = "res://broken_" + kind + ".gd"
		if FileAccess.file_exists(path):
			quit(5)
			return
		var broken = "func broken(:\n" if kind == "parse" else "func broken(): return undeclared_name\n"
		var file = FileAccess.open(path, FileAccess.WRITE)
		file.store_string("extends RefCounted\n" + broken)
		file.close()
		var rejected = load(path)
		if rejected != null and rejected.can_instantiate():
			quit(2)
			return
		file = FileAccess.open(path, FileAccess.WRITE)
		file.store_string("extends RefCounted\nclass Child:\n\tconst VALUE = 9\nstatic func answer():return Child.VALUE\n")
		file.close()
		var fixed = ResourceLoader.load(path, "", ResourceLoader.CACHE_MODE_IGNORE)
		if fixed == null or not fixed.can_instantiate() or fixed.answer() != 9:
			quit(3)
			return
		print("RECOVERED ", kind)
	quit(0)
