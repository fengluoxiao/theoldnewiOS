from __future__ import annotations

from pathlib import Path
import unittest
import json
import importlib.util
import tempfile


ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")
BACKEND = (ROOT / "firmware/ios/ModernFirmwareBackend.inc").read_text(encoding="utf-8")
SKIN = (ROOT / "firmware/ios/DeviceSkin.inc").read_text(encoding="utf-8")
BUILDER = (ROOT / "scripts/firmware/build.py").read_text(encoding="utf-8")
UI = (ROOT / "firmware/engine/aarch64_qemu_ui.h").read_text(encoding="utf-8")
UI_SOURCE = (ROOT / "firmware/engine/aarch64_qemu_ui.c").read_text(encoding="utf-8")
QEMU_ENTRY = (ROOT / "firmware/engine/aarch64_qemu_entry.c").read_text(encoding="utf-8")
JIT_HANDSHAKE = (ROOT / "firmware/ios/StikDebugHandshake.inc").read_text(encoding="utf-8")
JIT_PATCHER = (ROOT / "scripts/firmware/patch_qemu_stikjit_universal.py").read_text(encoding="utf-8")
ENTITLEMENTS = (ROOT / "ios/Config/OldNewiOS.entitlements").read_text(encoding="utf-8")
INFO = (ROOT / "ios/Config/Info.plist").read_text(encoding="utf-8")
SOURCES = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "firmware/ios/FirmwareCatalog.json").read_text(encoding="utf-8"))
COMPONENT_PLAN = (ROOT / "firmware/ios/IPSWRequiredComponents.inc").read_text(encoding="utf-8")
RANGE_DOWNLOADER = (ROOT / "firmware/ios/IPSWRangeDownload.inc").read_text(encoding="utf-8")
IPSW_TASKS = (ROOT / "firmware/ios/IPSWTasks.inc").read_text(encoding="utf-8")
IPSW_DOWNLOAD_UI = (ROOT / "firmware/ios/IPSWDownloads.inc").read_text(encoding="utf-8")


class AArch64AppBackendContractTests(unittest.TestCase):
    def test_folder_picker_avoids_as_copy_hook(self):
        self.assertIn('initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen', MAIN)
        self.assertIn('FileImportFix hooks the modern asCopy initializer', MAIN)

    def test_format_two_routes_to_distinct_aarch64_backend(self):
        self.assertIn('if ([manifest[@"format"] isEqual:@2])', MAIN)
        self.assertIn('ONFModernValidateManifest(root, manifest, error)', MAIN)
        self.assertIn('ONFModernQEMUArguments(folder, manifest, &error)', MAIN)
        self.assertIn('dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL)', BACKEND)
        self.assertIn('onios_aarch64_run', BACKEND)
        self.assertIn('qemu_ios_main', BACKEND)

    def test_jit_readiness_is_not_inferred_from_app_launch(self):
        self.assertIn('initWithDebuggerAttached:debuggerAttached', MAIN)
        self.assertIn('debuggerAttached = YES;', BACKEND)
        self.assertIn('#if TARGET_OS_SIMULATOR', BACKEND)
        self.assertIn('if (!debuggerAttached)', BACKEND)
        self.assertIn('.jit_ready = false', BACKEND)
        self.assertNotIn('_session->api.hostPrepare(', BACKEND)
        self.assertNotIn('_session->api.hostSetJIT(', BACKEND)
        self.assertIn('qemu_ios_jit_regions_ready', QEMU_ENTRY)
        self.assertIn('onios_aarch64_host_set_jit_ready(qemu_ios_host, true)', QEMU_ENTRY)
        self.assertIn('onios_aarch64_host_prepare(qemu_ios_host)', QEMU_ENTRY)

    def test_stikdebug_url_is_only_a_request_and_checks_attachment(self):
        self.assertIn('get-task-allow', JIT_HANDSHAKE)
        self.assertIn('csops(getpid(), ONFCSOpsStatus', JIT_HANDSHAKE)
        self.assertIn('ONFCSFlagDebugged', JIT_HANDSHAKE)
        self.assertIn('KERN_PROC_PID', JIT_HANDSHAKE)
        for item in ('bundle-id', 'pid', 'script-name'):
            self.assertIn(f'queryItemWithName:@"{item}"', JIT_HANDSHAKE)
        self.assertIn('ONFStikDebugScriptName = @"universal.js"', JIT_HANDSHAKE)
        self.assertIn('openURL:url options:@{}', JIT_HANDSHAKE)
        self.assertIn('if (opened) return;', JIT_HANDSHAKE)
        self.assertIn('ONFStikDebugDebuggerAttached()', JIT_HANDSHAKE)
        self.assertIn('ONFStikDebugSupportsURL()', JIT_HANDSHAKE)
        self.assertIn('iOS 16–17.3 不支持 StikDebug URL', JIT_HANDSHAKE)
        self.assertIn('等待 AltJIT/外部调试器附加', MAIN)
        self.assertIn('if (!ONFStikDebugSupportsURL())', JIT_HANDSHAKE)
        self.assertIn('beginWaitWithCompletion:completion', JIT_HANDSHAKE)
        self.assertIn('CACurrentMediaTime() + 60.0', JIT_HANDSHAKE)
        self.assertIn('UIApplicationDidBecomeActiveNotification', JIT_HANDSHAKE)
        self.assertIn('<key>get-task-allow</key>\n\t<true/>', ENTITLEMENTS)
        self.assertIn('<string>stikdebug</string>', INFO)

    def test_qemu_readiness_follows_real_tcg_region_protocol(self):
        self.assertIn('brk #0xf00d', JIT_PATCHER)
        self.assertIn('break_detach_jit_debugger();', JIT_PATCHER)
        self.assertIn('tcg_region_initial_alloc__locked(&tcg_init_ctx);', JIT_PATCHER)
        self.assertIn('qemu_ios_jit_regions_ready', JIT_PATCHER)
        self.assertIn('after": ["prepare breakpoint returned", "detach breakpoint returned"', JIT_PATCHER)
        self.assertIn('onios_aarch64_host_state(qemu_ios_host) != ONIOS_AARCH64_HOST_READY', QEMU_ENTRY)
        self.assertLess(QEMU_ENTRY.index('onios_aarch64_host_state(qemu_ios_host) != ONIOS_AARCH64_HOST_READY'),
                        QEMU_ENTRY.index('status = qemu_main_loop();'))

    def test_guest_gate_follows_prepared_region_and_simulator_bypass_is_explicit(self):
        patcher_path = ROOT / "scripts/firmware/patch_qemu_stikjit_universal.py"
        spec = importlib.util.spec_from_file_location("stikjit_patcher", patcher_path)
        patcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(patcher)
        fixture = (
            '#include "host/cpuinfo.h"\n' + patcher.OLD + '\n'
            'static void alloc_region(void) {\n' + patcher.OLD_CALL + '\n}\n'
            'static void tcg_region_init(void) {\n' + patcher.REGION_INIT + '\n'
        )
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "region.c"
            source.write_text(fixture, encoding="utf-8")
            report = patcher.patch(source)
            patched = source.read_text(encoding="utf-8")
        self.assertTrue(report['ready_callback_present'])
        prepare = patched.index('break_prepare_jit_region(buf_rx, size);')
        detach = patched.index('break_detach_jit_debugger();')
        region_init = patched.index('tcg_region_initial_alloc__locked(&tcg_init_ctx);')
        callback = patched.index('if (qemu_ios_jit_regions_ready) {')
        self.assertLess(prepare, detach)
        self.assertLess(detach, region_init)
        self.assertLess(region_init, callback)

        gate = MAIN.split('BOOL debuggerAttached = NO;', 1)[1].split(
            '[[arguments componentsJoinedByString:', 1)[0]
        self.assertIn('#if TARGET_OS_SIMULATOR', gate)
        simulator = gate.split('#if TARGET_OS_SIMULATOR', 1)[1].split('#else', 1)[0]
        device = gate.split('#else', 1)[1].split('#endif', 1)[0]
        self.assertIn('debuggerAttached = modern;', simulator)
        self.assertIn('ONFStikDebugDebuggerAttached()', device)
        backend_simulator = BACKEND.split('#if TARGET_OS_SIMULATOR', 1)[1].split('#endif', 1)[0]
        self.assertIn('debuggerAttached = YES;', backend_simulator)

    def test_host_tcg_jit_and_legacy_interpreter_are_distinct(self):
        host = SOURCES['host']
        runtimes = SOURCES['runtime_backends']
        self.assertEqual(host['minimum_ios'], '16.0')
        self.assertTrue(host['host_tcg_jit'])
        self.assertFalse(host['guest_aot'])
        self.assertFalse(host['dynamic_codesigning'])
        self.assertFalse(runtimes['legacy_arm32']['host_tcg_jit'])
        self.assertEqual(runtimes['legacy_arm32']['cpu_backend'], 'tcg-threaded-interpreter')
        self.assertTrue(runtimes['modern_aarch64_full_system']['host_tcg_jit'])
        self.assertFalse(runtimes['modern_aarch64_full_system']['guest_aot'])

    def test_modern_catalog_has_unixnu_component_plan(self):
        required = ["KernelCache", "DeviceTree", "StaticTrustCache",
                    "Cryptex1,SystemTrustCache", "OS", "Cryptex1,SystemOS"]
        modern = [item for item in CATALOG["firmwares"]
                  if int(str(item.get("version", "0")).split(".", 1)[0]) >= 17]
        self.assertGreaterEqual(len(modern), 5)
        for item in modern:
            self.assertTrue(set(required).issubset(item["components"]))
            self.assertTrue(item["url"].startswith("https://updates.cdn-apple.com/"))
        self.assertIn("IPSWRequiredComponents", COMPONENT_PLAN)
        self.assertIn("Cryptex1,SystemTrustCache", COMPONENT_PLAN)
        self.assertIn("Cryptex1,SystemOS", COMPONENT_PLAN)
        by_profile = {item.get('profile'): item for item in CATALOG['firmwares']}
        self.assertEqual(by_profile['ios-27.0.1-24A446']['device'], 'iPhone17,3')
        self.assertEqual(by_profile['ios-27.0.1-24A446']['pairedCloudOS']['build'], '23E5207q')
        self.assertEqual(by_profile['ios-17.7-21H16']['device'], 'iPhone15,2')
        self.assertIn('Ap,TrustedExecutionMonitor', by_profile['ios-17.7-21H16']['components'])
        self.assertIn('iBoot', by_profile['ios-27.0.1-24A446']['components'])

    def test_apple_component_downloader_is_range_bounded_and_resumable(self):
        for fragment in (
            'forHTTPHeaderField:@"Range"', 'Content-Range', 'statusCode != 206', 'If-Range',
            'archive changed during range acquisition', '0x06064b50',
            'Customer Erase Install (IPSW)', 'crc32(crc,',
            'IPSWRangeSHA256', '32ull << 20', 'pendingChunks',
            'workers.maxConcurrentOperationCount = 2',
            'writeToURL:marksURL options:NSDataWritingAtomic',
            'attributesOfFileSystemForPath',
            'NSOperationQueue *workers', 'ftruncate(descriptor',
            'IPSWRangeHashAt(descriptor', 'Customer Erase Install (IPSW)',
            'bootable', 'AEA decryption',
            'IPSWRangeAEAMetadata', 'aeaMetadataFile',
        ):
            self.assertIn(fragment, RANGE_DOWNLOADER)
        self.assertIn('range-fetching', IPSW_TASKS)
        self.assertIn('beginComponentDownload:item', IPSW_TASKS)
        self.assertIn('format-2 生成器未就绪', IPSW_DOWNLOAD_UI)
        self.assertIn('AEA 解密', IPSW_DOWNLOAD_UI)

    def test_qemu_storage_input_and_display_arguments_are_real_devices(self):
        for argument in (
            'virtio-blk-pci,drive=esp',
            'virtio-blk-device,drive=os',
            'virtio-blk-device,drive=systemos',
            'virtio-tablet-device',
            'virtio-multitouch-device',
            'virtio-keyboard-device',
            'name=opt/org.unixnu/ramfb-size,string=',
        ):
            self.assertIn(argument, BACKEND)
        self.assertIn('file=fat:', BACKEND)
        self.assertIn('@\"-display\", @\"none\"', BACKEND)
        self.assertIn('ONFModernBlockdev(@\"os\", @\"dmg\"', BACKEND)
        self.assertIn('ONFModernBlockdev(@\"systemos\", @\"dmg\"', BACKEND)
        self.assertIn('ONFModernValidateDiskInput(os, @\"OS\"', BACKEND)
        self.assertIn('ONFModernValidateDiskInput(systemOS, @\"SystemOS\"', BACKEND)
        self.assertIn('仍是 AEA1 加密卷', BACKEND)

    def test_frame_and_multitouch_are_connected_to_host_view(self):
        self.assertIn('qemu_ios_ui_display_info', BACKEND)
        self.assertIn('qemu_ios_ui_copy_frame', BACKEND)
        self.assertIn('qemu_ios_ui_touch', BACKEND)
        self.assertIn('ONIOS_AARCH64_TOUCH_SLOTS', BACKEND)
        self.assertIn('frameStride == frameWidth * 4', MAIN)
        self.assertIn('[self.modernBackend copyFrameInto:', MAIN)
        self.assertIn('self.modernBackend touchSlot:', MAIN)

    def test_device_controls_and_runstate_exports_are_integrated(self):
        self.assertIn('qemu_ios_ui_home', BACKEND)
        self.assertIn('qemu_ios_ui_pause', BACKEND)
        self.assertIn('qemu_ios_ui_resume', BACKEND)
        self.assertIn('qemu_ios_ui_shutdown', BACKEND)
        self.assertIn('qemu_ios_ui_pause', BACKEND)
        self.assertIn('qemu_ios_ui_resume', BACKEND)
        self.assertIn('self.modernBackend shutdown', MAIN)
        self.assertIn('buttonHandler', SKIN)

    def test_optional_dylib_embedding_and_proof_boundary_are_explicit(self):
        self.assertIn('OLDNEW_AARCH64_DYLIB', BUILDER)
        self.assertIn('Frameworks/libAArch64System.dylib', BUILDER)
        self.assertIn('guest_execution_proven', BUILDER)
        self.assertIn('ios_boot_proven', BUILDER)
        self.assertIn('false', BUILDER)


if __name__ == "__main__":
    unittest.main()
