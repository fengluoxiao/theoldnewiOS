#!/usr/bin/env python3
"""Prepare an isolated engine tree from a pinned upstream and local overlays."""
from pathlib import Path
import argparse
import json
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_REV = "e8e9d674a84903b14da0d9deb1dbe4f1dc735624"


def replace_once(path, before, after):
    text = path.read_text(encoding="utf-8")
    if text.count(before) != 1:
        raise RuntimeError(f"Upstream layout changed: {path}: {before!r}")
    path.write_text(text.replace(before, after), encoding="utf-8", newline="\n")


def prepare():
    upstream = ROOT / "engine"
    rev = subprocess.check_output(
        ["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True
    ).strip()
    if rev != UPSTREAM_REV:
        raise RuntimeError(f"Expected engine {UPSTREAM_REV}, got {rev}")
    destination = ROOT / "build/runtime"
    # Never delete or modify the user's checkout or the dependency submodule.
    if destination.exists():
        raise RuntimeError("build/runtime already exists; use the existing prepared tree or --clean")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        upstream, destination,
        ignore=shutil.ignore_patterns(".git", "target", "build", "Screenshots", "appdb"),
        symlinks=True,
    )
    shutil.copytree(ROOT / "runtime", destination, dirs_exist_ok=True)
    shutil.copytree(ROOT / "ios", destination / "platform/ios", dirs_exist_ok=True)
    from patch_boolean_abi import apply as patch_boolean_abi
    patch_boolean_abi(destination, replace_once)
    from patch_touch import apply as patch_touch
    patch_touch(destination, replace_once)
    from patch_touch_queries import apply as patch_touch_queries
    patch_touch_queries(destination, replace_once)
    from patch_touch_slop import apply as patch_touch_slop
    patch_touch_slop(destination, replace_once)
    from patch_gesture_cancellation import apply as patch_gesture_cancellation
    patch_gesture_cancellation(destination, replace_once)
    from patch_decorative_hit_testing import apply as patch_decorative_hit_testing
    patch_decorative_hit_testing(destination, replace_once)
    from patch_keyboard import apply as patch_keyboard
    patch_keyboard(destination, replace_once)
    from patch_layout import apply as patch_layout
    patch_layout(destination, replace_once)
    from patch_table import apply as patch_table
    patch_table(destination, replace_once)
    from patch_modal import apply as patch_modal
    patch_modal(destination, replace_once)
    from patch_rotation_hooks import apply as patch_rotation_hooks
    patch_rotation_hooks(destination, replace_once)
    from patch_text_input import apply as patch_text_input
    patch_text_input(destination, replace_once)
    from patch_printf import apply as patch_printf
    patch_printf(destination, replace_once)
    from patch_font_descriptor import apply as patch_font_descriptor
    patch_font_descriptor(destination, replace_once)
    from patch_traits_backdrop import apply as patch_traits_backdrop
    patch_traits_backdrop(destination, replace_once)
    from patch_scalar_math import apply as patch_scalar_math
    patch_scalar_math(destination, replace_once)
    from patch_math_leaf_contract import apply as patch_math_leaf_contract
    patch_math_leaf_contract(destination, replace_once)
    from patch_number_bridge import apply as patch_number_bridge
    patch_number_bridge(destination, replace_once)
    from patch_calendar_range import apply as patch_calendar_range
    patch_calendar_range(destination, replace_once)
    from patch_map_table import apply as patch_map_table
    patch_map_table(destination, replace_once)
    from patch_dispatch_queue_context import apply as patch_dispatch_queue_context
    patch_dispatch_queue_context(destination, replace_once)
    from patch_once_completion import apply as patch_once_completion
    patch_once_completion(destination, replace_once)
    from patch_application_urls import apply as patch_application_urls
    patch_application_urls(destination, replace_once)
    from patch_invocation import apply as patch_invocation
    patch_invocation(destination, replace_once)
    from patch_connection_request import apply as patch_connection_request
    patch_connection_request(destination, replace_once)
    from patch_dictionary_exports import apply as patch_dictionary_exports
    patch_dictionary_exports(destination, replace_once)
    from patch_archive_graph import apply as patch_archive_graph
    patch_archive_graph(destination, replace_once)
    from patch_malloc_statistics import apply as patch_malloc_statistics
    patch_malloc_statistics(destination, replace_once)
    from patch_mmap_ranges import apply as patch_mmap_ranges
    patch_mmap_ranges(destination, replace_once)
    from patch_guest_classes import apply as patch_guest_classes
    patch_guest_classes(destination, replace_once)
    from patch_audio_timeline import apply as patch_audio_timeline
    patch_audio_timeline(destination, replace_once)
    from patch_audio_packets import apply as patch_audio_packets
    patch_audio_packets(destination, replace_once)
    from patch_encoding import apply as patch_encoding
    patch_encoding(destination, replace_once)
    from patch_media_time import apply as patch_media_time
    patch_media_time(destination, replace_once)
    from patch_web_load import apply as patch_web_load
    patch_web_load(destination, replace_once)
    from patch_fs_errors import apply as patch_fs_errors
    patch_fs_errors(destination, replace_once)
    from patch_random_devices import apply as patch_random_devices
    patch_random_devices(destination, replace_once)
    from patch_socket_options import apply as patch_socket_options
    patch_socket_options(destination, replace_once)
    from patch_ifaddrs import apply as patch_ifaddrs
    patch_ifaddrs(destination, replace_once)
    from patch_dynamic_data import apply as patch_dynamic_data
    patch_dynamic_data(destination, replace_once)
    from patch_dynamic_guest_exports import apply as patch_dynamic_guest_exports
    patch_dynamic_guest_exports(destination, replace_once)
    from patch_framework_classes import apply as patch_framework_classes
    patch_framework_classes(destination, replace_once)
    from patch_framework_resources import apply as patch_framework_resources
    patch_framework_resources(destination, replace_once)
    from patch_gles_extensions import apply as patch_gles_extensions
    patch_gles_extensions(destination, replace_once)
    from patch_compressed_subimages import apply as patch_compressed_subimages
    patch_compressed_subimages(destination, replace_once)
    from patch_gles3_strings import apply as patch_gles3_strings
    patch_gles3_strings(destination, replace_once)
    from patch_host_call_symbols import apply as patch_host_call_symbols
    patch_host_call_symbols(destination, replace_once)
    from patch_ipa_metadata import apply as patch_ipa_metadata
    patch_ipa_metadata(destination, replace_once)
    from patch_shared_archive import apply as patch_shared_archive
    patch_shared_archive(destination, replace_once)
    from patch_bundle_resources import apply as patch_bundle_resources
    patch_bundle_resources(destination, replace_once)
    from patch_resource_packs import apply as patch_resource_packs
    patch_resource_packs(destination, replace_once)
    from patch_ui_images import apply as patch_ui_images
    patch_ui_images(destination, replace_once)
    from patch_catalog_casing import apply as patch_catalog_casing
    patch_catalog_casing(destination, replace_once)
    from patch_coretext_styles import apply as patch_coretext_styles
    patch_coretext_styles(destination, replace_once)
    from patch_buttons import apply as patch_buttons
    patch_buttons(destination, replace_once)
    from patch_inset_geometry import apply as patch_inset_geometry
    patch_inset_geometry(destination, replace_once)
    from patch_collection_views import apply as patch_collection_views
    patch_collection_views(destination, replace_once)
    from patch_bar_item_values import apply as patch_bar_item_values
    patch_bar_item_values(destination, replace_once)
    from patch_tab_navigation import apply as patch_tab_navigation
    patch_tab_navigation(destination, replace_once)
    from patch_sqlite_capabilities import apply as patch_sqlite_capabilities
    patch_sqlite_capabilities(destination, replace_once)
    from patch_eagl_readback import apply as patch_eagl_readback
    patch_eagl_readback(destination, replace_once)
    from patch_framebuffer_attachments import apply as patch_framebuffer_attachments
    patch_framebuffer_attachments(destination, replace_once)
    from patch_es1_present_cache import apply as patch_es1_present_cache
    patch_es1_present_cache(destination, replace_once)
    from patch_es1_multisample import apply as patch_es1_multisample
    patch_es1_multisample(destination, replace_once)
    from patch_es2_context_cache import apply as patch_es2_context_cache
    patch_es2_context_cache(destination, replace_once)
    from patch_es2_gpu_copy import apply as patch_es2_gpu_copy
    patch_es2_gpu_copy(destination, replace_once)
    from patch_direct_orientation import apply as patch_direct_orientation
    patch_direct_orientation(destination, replace_once)
    from patch_present_arbitration import apply as patch_present_arbitration
    patch_present_arbitration(destination, replace_once)
    from patch_nib_root_outlets import apply as patch_nib_root_outlets
    patch_nib_root_outlets(destination, replace_once)
    from patch_present_pacing import apply as patch_present_pacing
    patch_present_pacing(destination, replace_once)
    from patch_runloop_timer_deadlines import apply as patch_runloop_timer_deadlines
    patch_runloop_timer_deadlines(destination, replace_once)
    from patch_runloop_sources import apply as patch_runloop_sources
    patch_runloop_sources(destination, replace_once)
    from patch_display_link_timing import apply as patch_display_link_timing
    patch_display_link_timing(destination, replace_once)
    from patch_color_drawing import apply as patch_color_drawing
    patch_color_drawing(destination, replace_once)
    from patch_bulk_memory import apply as patch_bulk_memory
    patch_bulk_memory(destination, replace_once)
    from patch_present_resolution import apply as patch_present_resolution
    patch_present_resolution(destination, replace_once)
    from patch_thread_storage import apply as patch_thread_storage
    patch_thread_storage(destination, replace_once)
    from patch_dispatch_semaphores import apply as patch_dispatch_semaphores
    patch_dispatch_semaphores(destination, replace_once)
    from patch_pthread_attributes import apply as patch_pthread_attributes
    patch_pthread_attributes(destination, replace_once)
    from patch_mutex_contract import apply as patch_mutex_contract
    patch_mutex_contract(destination, replace_once)
    from patch_native_services import apply as patch_native_services
    patch_native_services(destination, replace_once)
    from patch_motion import apply as patch_motion
    patch_motion(destination, replace_once)
    from patch_microphone import apply as patch_microphone
    patch_microphone(destination, replace_once)
    from patch_audio_route import apply as patch_audio_route
    patch_audio_route(destination, replace_once)
    from patch_media_services import apply as patch_media_services
    patch_media_services(destination, replace_once)
    from patch_native_widgets import apply as patch_native_widgets
    patch_native_widgets(destination, replace_once)
    from patch_camera_devices import apply as patch_camera_devices
    patch_camera_devices(destination, replace_once)
    from patch_camera_picker import apply as patch_camera_picker
    patch_camera_picker(destination, replace_once)
    from patch_animation_scope import apply as patch_animation_scope
    patch_animation_scope(destination, replace_once)
    from patch_camera_application import apply as patch_camera_application
    patch_camera_application(destination, replace_once)
    from patch_application_launch import apply as patch_application_launch
    patch_application_launch(destination, replace_once)
    from patch_music_application import apply as patch_music_application
    patch_music_application(destination, replace_once)
    from patch_native_media import apply as patch_native_media
    patch_native_media(destination, replace_once)
    from patch_remote_commands import apply as patch_remote_commands
    patch_remote_commands(destination, replace_once)
    from patch_online_media import apply as patch_online_media
    patch_online_media(destination, replace_once)
    from patch_http_cookies import apply as patch_http_cookies
    patch_http_cookies(destination, replace_once)
    from patch_xml_tree_abi import apply as patch_xml_tree_abi
    patch_xml_tree_abi(destination, replace_once)
    from patch_http_headers import apply as patch_http_headers
    patch_http_headers(destination, replace_once)
    from patch_url_resolution import apply as patch_url_resolution
    patch_url_resolution(destination, replace_once)
    from patch_json_lifetime import apply as patch_json_lifetime
    patch_json_lifetime(destination, replace_once)
    from patch_foundation_removal import apply as patch_foundation_removal
    patch_foundation_removal(destination, replace_once)
    from patch_foundation_enumeration import apply as patch_foundation_enumeration
    patch_foundation_enumeration(destination, replace_once)
    from patch_table_contracts import apply as patch_table_contracts
    patch_table_contracts(destination, replace_once)
    from patch_counted_set import apply as patch_counted_set
    patch_counted_set(destination, replace_once)
    from patch_string_drawing import apply as patch_string_drawing
    patch_string_drawing(destination, replace_once)
    from patch_document_ui import apply as patch_document_ui
    patch_document_ui(destination, replace_once)
    from patch_preference_domains import apply as patch_preference_domains
    patch_preference_domains(destination, replace_once)
    from patch_button_attributed import apply as patch_button_attributed
    patch_button_attributed(destination, replace_once)
    from patch_button_factory import apply as patch_button_factory
    patch_button_factory(destination, replace_once)
    from patch_image_view_metrics import apply as patch_image_view_metrics
    patch_image_view_metrics(destination, replace_once)
    from patch_navigation_bars import apply as patch_navigation_bars
    patch_navigation_bars(destination, replace_once)
    from patch_bar_item_updates import apply as patch_bar_item_updates
    patch_bar_item_updates(destination, replace_once)
    from patch_controller_containment import apply as patch_controller_containment
    patch_controller_containment(destination, replace_once)
    from patch_tint_inheritance import apply as patch_tint_inheritance
    patch_tint_inheritance(destination, replace_once)
    from patch_shared_system_resources import apply as patch_shared_system_resources
    patch_shared_system_resources(destination, replace_once)
    from patch_mach_exceptions import apply as patch_mach_exceptions
    patch_mach_exceptions(destination, replace_once)
    from patch_glkit import apply as patch_glkit
    patch_glkit(destination, replace_once)
    from patch_layer_display import apply as patch_layer_display
    patch_layer_display(destination, replace_once)
    from patch_layer_layout import apply as patch_layer_layout
    patch_layer_layout(destination, replace_once)
    from patch_layer_scale import apply as patch_layer_scale
    patch_layer_scale(destination, replace_once)
    from patch_layer_bitmap_bounds import apply as patch_layer_bitmap_bounds
    patch_layer_bitmap_bounds(destination, replace_once)
    from patch_replicator_layer import apply as patch_replicator_layer
    patch_replicator_layer(destination, replace_once)
    from patch_operations import apply as patch_operations
    patch_operations(destination, replace_once)
    from patch_dispatch_main import apply as patch_dispatch_main
    patch_dispatch_main(destination, replace_once)
    from patch_dispatch_workers import apply as patch_dispatch_workers
    patch_dispatch_workers(destination, replace_once)
    from patch_javascript_core import apply as patch_javascript_core
    patch_javascript_core(destination, replace_once)
    from patch_date_parser import apply as patch_date_parser
    patch_date_parser(destination, replace_once)
    replace_once(destination / 'build.rs', '"date_parser"] {',
                 '"date_parser", "text_measurement"] {')
    from patch_arc import apply as patch_arc
    patch_arc(destination, replace_once)
    from patch_imported_music import apply as patch_imported_music
    patch_imported_music(destination, replace_once)
    from patch_scroll_containers import apply as patch_scroll_containers
    patch_scroll_containers(destination, replace_once)
    from patch_foundation_duplicates import apply as patch_foundation_duplicates
    patch_foundation_duplicates(destination, replace_once)
    from patch_table_display import apply as patch_table_display
    patch_table_display(destination, replace_once)
    from patch_table_updates import apply as patch_table_updates
    patch_table_updates(destination, replace_once)
    from patch_collection_updates import apply as patch_collection_updates
    patch_collection_updates(destination, replace_once)
    # A null callback otherwise reaches the interpreter with only the return
    # trampoline in LR. Report its origin without altering the call or result.
    abi = destination / "src/abi.rs"
    for signature in ["    fn call_from_host(&self, env: &mut Environment, args: P) -> R;",
                      "    pub fn call_without_pushing_stack_frame(self, env: &mut Environment) {"]:
        replace_once(abi, signature, "    #[track_caller]\n" + signature)
    for target, indent in [("self", "        "), ("*self", "                ")]:
        branch = f".branch_with_link({target}, env.dyld.return_to_host_routine());"
        replace_once(abi, branch, branch + "\n" + indent +
            'if self.addr_with_thumb_bit() & !1 == 0 {\n' + indent +
            '    log!("[CALLBACK-ERROR] null guest function from {} previous_pc={:?} previous_lr={:?}", std::panic::Location::caller(), old_pc, old_lr);\n' +
            indent + "}")
    from patch_scroll_interaction import apply as patch_scroll_interaction
    patch_scroll_interaction(destination, replace_once)
    from patch_dispatch_depth import apply as patch_dispatch_depth
    patch_dispatch_depth(destination, replace_once)
    from patch_host_imps import apply as patch_host_imps
    patch_host_imps(destination, replace_once)
    from patch_runtime_contracts import apply as patch_runtime_contracts
    patch_runtime_contracts(destination, replace_once)
    from patch_navigation_palettes import apply as patch_navigation_palettes
    patch_navigation_palettes(destination, replace_once)
    from patch_resizable_images import apply as patch_resizable_images
    patch_resizable_images(destination, replace_once)
    from patch_super_stret import apply as patch_super_stret
    patch_super_stret(destination, replace_once)
    from patch_class_method_handles import apply as patch_class_method_handles
    patch_class_method_handles(destination, replace_once)
    from patch_bitmap_formats import apply as patch_bitmap_formats
    patch_bitmap_formats(destination, replace_once)
    from patch_native_bitmap_drawing import apply as patch_native_bitmap_drawing
    patch_native_bitmap_drawing(destination, replace_once)
    from patch_collection_supplementary import apply as patch_collection_supplementary
    patch_collection_supplementary(destination, replace_once)
    from patch_image_context import apply as patch_image_context
    patch_image_context(destination, replace_once)
    from patch_game_profiles import apply as patch_game_profiles
    patch_game_profiles(destination, replace_once)
    view_source = destination / "src/frameworks/uikit/ui_view.rs"
    with view_source.open("a", encoding="utf-8", newline="\n") as f:
        f.write('\nmod oldnewios_trace;\n')
    replace_once(view_source,
        '- (id)hitTest:(CGPoint)point withEvent:(id)event {',
        '- (id)hitTest:(CGPoint)point withEvent:(id)event {\n    oldnewios_trace::on_touch(env);')
    replace_once(view_source,
        '    if env.objc.borrow::<UIViewHostObject>(this).clears_context_before_drawing {',
        '    // UIView draws in UIKit coordinates (origin at the top left).\n'
        '    use crate::frameworks::core_graphics::cg_context::{CGContextSaveGState, CGContextRestoreGState, CGContextTranslateCTM, CGContextScaleCTM};\n'
        '    CGContextSaveGState(env, context);\n'
        '    CGContextTranslateCTM(env, context, 0.0, bounds.size.height);\n'
        '    CGContextScaleCTM(env, context, 1.0, -1.0);\n'
        '    if env.objc.borrow::<UIViewHostObject>(this).clears_context_before_drawing {')
    replace_once(view_source,
        '    () = msg![env; this drawRect:bounds];\n    UIGraphicsPopContext(env);',
        '    () = msg![env; this drawRect:bounds];\n    UIGraphicsPopContext(env);\n'
        '    CGContextRestoreGState(env, context);')
    from patch_composition import apply as patch_composition
    patch_composition(destination, replace_once)
    from patch_bitmap_composition_alpha import apply as patch_bitmap_composition_alpha
    patch_bitmap_composition_alpha(destination, replace_once)
    from patch_layer_masks import apply as patch_layer_masks
    patch_layer_masks(destination, replace_once)
    from patch_slider_images import apply as patch_slider_images
    patch_slider_images(destination, replace_once)
    from patch_layout_fitting import apply as patch_layout_fitting
    patch_layout_fitting(destination, replace_once)
    from patch_playback_ui_batch import apply as patch_playback_ui_batch
    patch_playback_ui_batch(destination, replace_once)
    from patch_host_controls import apply as patch_host_controls
    patch_host_controls(destination, replace_once)
    replace_once(destination / "src/frameworks/opengles/gles_guest.rs",
        'unsafe fn clamp_fog_state_values(gles: &mut dyn GLES) -> Option<(f32, f32)> {',
        'unsafe fn clamp_fog_state_values(gles: &mut dyn GLES) -> Option<(f32, f32)> {\n'
        '    // Fixed-function fog state does not exist in OpenGL ES 2/3.\n'
        '    if gles.is_es2() { return None; }')
    replace_once(destination / "src/frameworks/core_animation/composition.rs",
        '    window.swap_window();',
        '    window.swap_window();\n'
        '    {\n'
        '        use std::sync::atomic::{AtomicU32, Ordering};\n'
        '        static FRAMES: AtomicU32 = AtomicU32::new(0);\n'
        '        let frame = FRAMES.fetch_add(1, Ordering::Relaxed) + 1;\n'
        '        if frame == 1 { log!("[UIKIT-PRESENT] first guest UI frame"); }\n'
        '        if frame == 60 { log!("[UIKIT-PRESENT] guest UI frame 60 reached"); }\n'
        '    }')
    replace_once(view_source,
        '    env.framework_state.uikit.ui_view.views.push(this);',
        '    env.framework_state.uikit.ui_view.views.push(this);\n'
        '    // Newly exposed custom views need their first deferred draw.\n'
        '    let ui_view_class = env.objc.get_known_class("UIView", &mut env.mem);\n'
        '    let draw_rect = env.objc.lookup_selector("drawRect:").unwrap();\n'
        '    let draw_layer = env.objc.lookup_selector("drawLayer:inContext:").unwrap();\n'
        '    if env.objc.class_overrides_method_of_superclass(view_class, draw_rect, ui_view_class)\n'
        '        || env.objc.class_overrides_method_of_superclass(view_class, draw_layer, ui_view_class) {\n'
        '        () = msg![env; layer setNeedsDisplay];\n'
        '    }')
    # Old libstdc++ constructors do not preserve r0; AAPCS callers use the
    # returned `this` to chain operations. Route only declared ABI adapters
    # through the host while leaving the original library bodies callable.
    replace_once(destination / "src/libc.rs", 'pub mod cxxabi;',
                 'pub mod cxxabi;\npub mod cxx_constructors;')
    replace_once(destination / "src/libc.rs", '        cxxabi::FUNCTIONS,',
                 '        cxxabi::FUNCTIONS,\n        cxx_constructors::FUNCTIONS,')
    linker = destination / "src/dyld.rs"
    # External relocations must use the real guest C++ runtime when present.
    # Inherited RTTI/personality placeholders otherwise override its vtables
    # before the existing guest-symbol lookup can run, breaking catch matching.
    replace_once(linker,
        '            let target: ConstVoidPtr = if let Some(name) = name.strip_prefix("_OBJC_CLASS_$_") {',
        '            let guest_cxx = if (name.starts_with("__Z") || name.starts_with("___cxa_")\n'
        '                || name.starts_with("___gxx_") || name.starts_with("__Unwind_"))\n'
        '                && !crate::libc::cxx_constructors::is_adapter(name) {\n'
        '                bins.iter().find_map(|bin| bin.exported_symbols.get(name)).copied()\n'
        '            } else { None };\n'
        '            let target: ConstVoidPtr = if let Some(address) = guest_cxx {\n'
        '                Ptr::from_bits(address)\n'
        '            } else if let Some(name) = name.strip_prefix("_OBJC_CLASS_$_") {')
    replace_once(linker,
        '                .flat_map(|other_bin| other_bin.exported_symbols.get(name))',
        '                .filter(|_| !crate::libc::cxx_constructors::is_adapter(name))\n'
        '                .flat_map(|other_bin| other_bin.exported_symbols.get(name))')
    replace_once(linker, '            for other_bin in bins {',
        '            for other_bin in bins.iter().filter(|_| !crate::libc::cxx_constructors::is_adapter(symbol)) {')
    replace_once(linker,
        '        for dylib in bins.iter() {\n            if let Some(&addr) = dylib.exported_symbols.get(symbol) {',
        '        for dylib in bins.iter().filter(|_| !crate::libc::cxx_constructors::is_adapter(symbol)) {\n'
        '            if let Some(&addr) = dylib.exported_symbols.get(symbol) {')
    # Apply provider-aware arithmetic routing after the C++ adapter exclusions,
    # preserving both decisions in the shared guest-symbol lookup.
    from patch_native_integer_builtins import apply as patch_native_integer_builtins
    patch_native_integer_builtins(destination, replace_once)
    from patch_dynamic_handle_exports import apply as patch_dynamic_handle_exports
    patch_dynamic_handle_exports(destination, replace_once)
    # Reuse modern iOS ImageIO for bulk decoding. Only owned RGBA data crosses
    # back into the guest-facing Image abstraction; keep legacy format fallback.
    replace_once(destination / "src/image.rs",
        'use std::ffi::{c_int, c_uchar, CStr};',
        '#[cfg(target_os = "ios")]\nmod native_apple;\n\nuse std::ffi::{c_int, c_uchar, CStr};')
    replace_once(destination / "src/image.rs",
        '    pub fn from_bytes(bytes: &[u8]) -> Result<Image, String> {',
        '    pub fn from_bytes(bytes: &[u8]) -> Result<Image, String> {\n'
        '        #[cfg(target_os = "ios")]\n'
        '        if let Some((pixels, dimensions)) = native_apple::decode(bytes) {\n'
        '            return Ok(Self::from_pixel_vec(pixels, dimensions));\n'
        '        }')
    replace_once(
        destination / "Cargo.toml",
        'touchHLE_dynarmic_wrapper = { path = "src/cpu/dynarmic_wrapper" }',
        '# CPU backend: pure ARM32 interpreter (runtime/src/cpu.rs).',
    )
    from patch_render_diagnostics import apply as patch_render_diagnostics
    patch_render_diagnostics(destination, replace_once)
    replace_once(destination / "Cargo.toml", 'regex = "1.10.0"',
                 'regex = "1.10.0"\nglob = "=0.3.4"\nlibloading = "=0.8.9"\nprost = "=0.13.5"')
    replace_once(destination / "src/frameworks.rs", '    foundation: foundation::State,',
                 '    foundation: foundation::State,\n    libicucore: libicucore::State,')
    replace_once(
        destination / "platform/ios/rust-entry/Cargo.toml",
        'name = "hyperhle_core"', 'name = "oldnewios_core"',
    )
    # The old license generator unconditionally opened Dynarmic files, even
    # without linking it. Keep its generated file for the credits UI, accurately
    # stating that this build does not include that backend.
    build_script = destination / "build.rs"
    text = build_script.read_text(encoding="utf-8")
    a = text.index("    // Summarise the licensing of Dynarmic")
    b = text.index("    // libc++_shared.so", a)
    text = text[:a] + '''    std::fs::write(
        out_dir.join("dynarmic_license.txt"),
        "Dynarmic is not included. OldNewiOS uses a pure ARM32 interpreter.\\n",
    ).unwrap();

''' + text[b:]
    build_script.write_text(text, encoding="utf-8", newline="\n")
    # The inherited JIT port guesses returns after undefined instructions.
    # That would hide gaps in a new interpreter and corrupt guest state.
    environment = destination / "src/environment.rs"
    text = environment.read_text(encoding="utf-8")
    a = text.index("    fn debug_cpu_error(&mut self, error: cpu::CpuError) {")
    b = text.index("    /// Used to check whether a debugger", a)
    text = text[:a] + '''    fn debug_cpu_error(&mut self, error: cpu::CpuError) {
        let pc = self.cpu.last_instruction_address();
        self.cpu.regs_mut()[cpu::Cpu::PC] = pc;
        self.cpu.dump_regs();
        if self.gdb_server.is_none() {
            panic!("Guest execution stopped at {pc:#010x}: {error:?}");
        }
        echo!("Debuggable error at {pc:#010x}: {error:?}");
        self.enter_debugger(Some(error));
    }

''' + text[b:]
    environment.write_text(text, encoding="utf-8", newline="\n")
    # Assertions are noreturn guest failures. The inherited port logs and
    # returns, continuing with invalid state (and even falling into literals).
    # Unwind to the existing iOS FFI catcher instead of looping or killing it.
    stdlib = destination / "src/libc/stdlib.rs"
    text = stdlib.read_text(encoding="utf-8")
    for name in ("__assert_rtn", "__assert", "__assert_fail"):
        start = text.index(f"fn {name}(")
        end = text.index("\n}", start) + 2
        block = text[start:end]
        if block.count("    log!(") != 1:
            raise RuntimeError(f"Unexpected assertion implementation: {name}")
        text = text[:start] + block.replace("    log!(", "    panic!(", 1) + text[end:]
    start = text.index("fn abort(")
    end = text.index("\n}", start) + 2
    block = text[start:end]
    if block.count("std::process::exit(1);") != 1:
        raise RuntimeError("Unexpected abort implementation")
    text = text[:start] + block.replace("std::process::exit(1);", 'panic!("Guest called abort()");') + text[end:]
    stdlib.write_text(text, encoding="utf-8", newline="\n")
    licenses = destination / "src/licenses.rs"
    text = licenses.read_text(encoding="utf-8")
    text = text.replace(
        'touchHLE, and therefore this executable, incorporates the library Dynarmic:',
        'OldNewiOS uses an ARM32 interpreter derived from moleworld-dev/touchhle-arm-interpreter (MPL-2.0).',
    )
    for line in ['    writeln!(out, "{DYNARMIC_BOOST_DESCRIPTION}")?;\n',
                 '    writeln!(out, "{DYNARMIC_BOOST_LICENSE}")?;\n']:
        text = text.replace(line, '')
    licenses.write_text(text, encoding="utf-8", newline="\n")
    # Surface actual frame presentation to the native host. An FPS average can
    # remain zero while a game is still loading or has only submitted one frame.
    library = destination / "src/lib.rs"
    replace_once(library,
        'static HOST_FPS_BITS: AtomicU32 = AtomicU32::new(0);',
        'static HOST_FPS_BITS: AtomicU32 = AtomicU32::new(0);\n'
        '#[cfg(target_os = "ios")]\nstatic HOST_FRAME_COUNT: AtomicU32 = AtomicU32::new(0);')
    replace_once(library,
        '    HOST_FPS_BITS.store(0, Ordering::Release);',
        '    HOST_FPS_BITS.store(0, Ordering::Release);\n'
        '    HOST_FRAME_COUNT.store(0, Ordering::Release);')
    with library.open('a', encoding='utf-8', newline='\n') as f:
        f.write('''
#[cfg(target_os = "ios")]
pub fn host_frame_count() -> u32 { HOST_FRAME_COUNT.load(Ordering::Acquire) }
#[cfg(target_os = "ios")]
pub(crate) fn report_host_frame() {
    HOST_FRAME_COUNT.fetch_add(1, Ordering::Release);
    oldnewios_frame_times::presented();
}
#[cfg(target_os = "ios")]
mod oldnewios_frame_times;
''')
    replace_once(destination / 'src/window.rs',
        '    pub fn swap_window(&self) {\n        self.window.gl_swap_window();\n    }',
        '    pub fn swap_window(&self) {\n        self.window.gl_swap_window();\n'
        '        #[cfg(target_os = "ios")]\n        crate::report_host_frame();\n    }')
    entry = destination / 'platform/ios/rust-entry/src/lib.rs'
    with entry.open('a', encoding='utf-8', newline='\n') as f:
        f.write('''
#[no_mangle]
pub extern "C" fn touchhle_ios_presented_frames() -> u32 { touchHLE::host_frame_count() }
''')
    # No alternate JIT packaging modes or JIT source tree in the prepared build.
    from patch_text_style_contracts import apply as patch_text_style_contracts
    patch_text_style_contracts(destination,replace_once)
    from patch_original_providers import apply as patch_original_providers
    patch_original_providers(destination,replace_once)
    from patch_original_ui_transport import apply as patch_original_ui_transport
    patch_original_ui_transport(destination,replace_once)
    from patch_coretext_native_fonts import apply as patch_coretext_native_fonts
    patch_coretext_native_fonts(destination,replace_once)
    from patch_original_runloop import apply as patch_original_runloop
    patch_original_runloop(destination,replace_once)
    from patch_dispatch_objects import apply as patch_dispatch_objects
    patch_dispatch_objects(destination,replace_once)
    from patch_objc_guest_layout import apply as patch_objc_guest_layout
    patch_objc_guest_layout(destination,replace_once)
    from patch_frontboard_scene_settings import apply as patch_frontboard_scene_settings
    patch_frontboard_scene_settings(destination,replace_once)
    replace_once(destination/'build.rs','"legacy_controls", "core_text_fonts"] {',
                 '"legacy_controls", "core_text_fonts", "front_board"] {')
    for relative in ["vendor/dynarmic", "src/cpu/dynarmic_wrapper"]:
        path = destination / relative
        if path.exists():
            shutil.rmtree(path)
    for path in (destination / "platform/ios/Config").glob("*TrollStore*"):
        path.unlink()
    (destination / "OLDNEWIOS_BUILD.json").write_text(json.dumps({
        "engine_commit": rev,
        "interpreter_commit": "c3df30cc84f64c618f0fef234b1792c8d2bafa8a",
        "cpu_backend": "interpreter", "guest_jit": False, "guest_aot": False,
        "ui_backend": "original-uikit", "original_uikit_required": True,
    }, indent=2) + "\n", encoding="utf-8")
    from scan_cached_framework_contracts import api_surface_losses
    protected = {'UIView', 'UIScrollView', 'UITableView', 'UICollectionView',
                 'UIViewController', 'UINavigationController', 'NSObject',
                 'NSArray', 'NSDictionary', 'NSSet', 'NSString', 'NSOperation'}
    lost = [entry for entry in api_surface_losses(upstream,destination)
            if entry['receiver'] in protected]
    if lost:
        raise RuntimeError('Preparation removed existing core APIs: '+json.dumps(lost))
    print(f"Prepared interpreter-only engine: {destination}; core API surface preserved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", action="store_true", help="Replace only build/runtime")
    args = parser.parse_args()
    if args.clean:
        target = (ROOT / "build/runtime").resolve()
        if target.parent != (ROOT / "build").resolve():
            raise RuntimeError("Unexpected preparation directory")
        if target.exists():
            shutil.rmtree(target)
    prepare()
