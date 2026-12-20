extends SceneTree

# Render plain color swatches using distinct, generated CanvasItem programs.
const WIDTH = 256
var tile_count := 8
var batches := 2
var repeats := 2
var shader_path := "rendering/shader_compiler/shader_cache/async_write_gles3"

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		quit(2)
		return
	tile_count = int(args[0])
	batches = int(args[1])
	repeats = int(args[2])
	run.call_deferred()

func swatch(n: int, x: int) -> ColorRect:
	var rect := ColorRect.new()
	rect.position = Vector2(x * 4, 0)
	rect.size = Vector2(4, 16)
	var shader := Shader.new()
	shader.code = """shader_type canvas_item;
render_mode unshaded;
void fragment() {
	COLOR = vec4(%d.0, %d.0, %d.0, 255.0) / 255.0;
}""" % [(n * 17 + 11) % 251, (n * 23 + 37) % 253, (n * 67 + 53) % 249]
	var mat := ShaderMaterial.new()
	mat.shader = shader
	rect.material = mat
	return rect

func run() -> void:
	root.unfocusable = true
	if RenderingServer.get_current_rendering_method() != "gl_compatibility":
		push_error("Use GL Compatibility for this check.")
		quit(3)
		return
	var target := SubViewport.new()
	target.disable_3d = true
	target.size = Vector2i(WIDTH, 16)
	target.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(target)
	await RenderingServer.frame_post_draw
	var samples := []
	for batch in batches:
		for rep in repeats:
			await process_frame
			var begin := Time.get_ticks_usec()
			for i in tile_count:
				target.add_child(swatch(batch * tile_count + i, i))
			# A separate render thread may finish an earlier frame after setup.
			await RenderingServer.frame_pre_draw
			var draw_start := Time.get_ticks_usec()
			await RenderingServer.frame_post_draw
			var end := Time.get_ticks_usec()
			var img := target.get_texture().get_image()
			if img == null or img.is_empty() or draw_start < begin or end < draw_start:
				quit(4)
				return
			var colors := []
			for i in tile_count:
				colors.append(img.get_pixel(i * 4 + 2, 8).to_html())
			samples.append({"draw_us": end - draw_start, "setup_draw_us": end - begin, "pixels": colors})
			for node in target.get_children():
				node.free()
	print("CACHE_RESULT ", JSON.stringify({
		"registered": ProjectSettings.has_setting(shader_path),
		"async": ProjectSettings.get_setting(shader_path, false),
		"samples": samples,
	}))
	quit()
