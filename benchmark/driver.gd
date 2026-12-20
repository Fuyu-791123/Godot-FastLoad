extends Node

# The scene does not declare static dependencies on any of the timed files.
func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		_fail("Expected the shape, entry count and loading strategy.")
		return
	var shape := args[0]
	var count := int(args[1])
	var grouped := args[2] == "group"
	var paths := PackedStringArray()
	for i in count:
		paths.append("res://members/m%d.gd" % i)
	var bundle := "res://bundle.gd"
	for path in paths:
		if ResourceLoader.has_cached(path):
			_fail("Cold set already in the resource cache.")
			return
	if ResourceLoader.has_cached(bundle) or ResourceLoader.has_cached("res://shared.gd"):
		_fail("Shared script already cached.")
		return

	var held := []
	var wrapper
	var longest := 0
	var memory_start := OS.get_static_memory_usage()
	var start := Time.get_ticks_usec()
	if grouped:
		wrapper = load(bundle)
		var duration := Time.get_ticks_usec() - start
		longest = duration
		if not wrapper or not wrapper.can_instantiate():
			_fail("Failed to compile the bundle.")
			return
		held.assign(wrapper.MEMBERS)
	else:
		for path in paths:
			var tick := Time.get_ticks_usec()
			var item = load(path)
			longest = maxi(longest, Time.get_ticks_usec() - tick)
			held.append(item)
	var cold := Time.get_ticks_usec() - start
	var memory_loaded := OS.get_static_memory_usage()
	if held.size() != count:
		_fail("Unexpected closure size.")
		return
	for i in count:
		if not held[i] is GDScript or not held[i].can_instantiate() or held[i].resource_path != paths[i]:
			_fail("Missing or wrong script at %d" % i)
			return
	start = Time.get_ticks_usec()
	var checksum := 0
	for entry in held:
		var member = entry.new()
		checksum += member.evaluate()
	var instantiate := Time.get_ticks_usec() - start
	var expected := count * (count - 1) / 2 + 7 * count
	if checksum != expected:
		_fail("Unexpected result.")
		return

	# Use identical repeated lookups on both sides, while the members remain alive.
	start = Time.get_ticks_usec()
	for i in count:
		if not is_same(load(paths[i]), held[i]):
			_fail("Warm identity mismatch.")
			return
	var warm := Time.get_ticks_usec() - start
	# The wrapper-only estimate is available on the individual side, once all
	# members are resident. Do not subtract this from the measured cold result.
	start = Time.get_ticks_usec()
	var warm_bundle = load(bundle)
	var wrapper_time := Time.get_ticks_usec() - start
	if not warm_bundle or not warm_bundle.can_instantiate() or warm_bundle.MEMBERS.size() != count:
		_fail("Invalid warm bundle.")
		return
	for i in count:
		if not is_same(warm_bundle.MEMBERS[i], held[i]):
			_fail("Bundle lost member identity.")
			return
	var version := Engine.get_version_info()
	var payload := {
		"version": version.string, "revision": version.hash,
		"shape": shape, "count": count, "strategy": args[2],
		"cold_us": cold, "max_sync_us": longest, "instantiate_us": instantiate,
		"warm_us": warm, "wrapper_after_us": wrapper_time,
		"static_start": memory_start, "static_loaded": memory_loaded,
		"static_peak": OS.get_static_memory_peak_usage(), "checksum": checksum
	}
	print("BENCH ", JSON.stringify(payload))
	get_tree().quit(0)


func _fail(reason: String) -> void:
	push_error(reason)
	get_tree().quit(2)
