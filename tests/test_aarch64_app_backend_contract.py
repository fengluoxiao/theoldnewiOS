from __future__ import annotations

from pathlib import Path
import unittest
import json
import hashlib
import importlib.util
import plistlib
import struct
import tempfile
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")
BACKEND = (ROOT / "firmware/ios/ModernFirmwareBackend.inc").read_text(encoding="utf-8")
SKIN = (ROOT / "firmware/ios/DeviceSkin.inc").read_text(encoding="utf-8")
BUILDER = (ROOT / "scripts/firmware/build.py").read_text(encoding="utf-8")
JIT_ENTITLEMENTS_FILE = ROOT / "ios/Config/OldNewiOS.entitlements"
UI = (ROOT / "firmware/engine/aarch64_qemu_ui.h").read_text(encoding="utf-8")
UI_SOURCE = (ROOT / "firmware/engine/aarch64_qemu_ui.c").read_text(encoding="utf-8")
QEMU_ENTRY = (ROOT / "firmware/engine/aarch64_qemu_entry.c").read_text(encoding="utf-8")
HOST_BRIDGE_HEADER = (ROOT / "firmware/engine/aarch64_host_bridge.h").read_text(encoding="utf-8")
HOST_BRIDGE_SOURCE = (ROOT / "firmware/engine/aarch64_host_bridge.c").read_text(encoding="utf-8")
JIT_HANDSHAKE = (ROOT / "firmware/ios/StikDebugHandshake.inc").read_text(encoding="utf-8")
JIT_SCRIPT = (ROOT / "firmware/ios/idroidmony-jit.js").read_text(encoding="utf-8")
JIT_PATCH = (ROOT / "scripts/firmware/idroidmony-low-jit.patch").read_text(encoding="utf-8")
JIT_PATCHER = (ROOT / "scripts/firmware/patch_qemu_stikjit_universal.py").read_text(encoding="utf-8")
ENTITLEMENTS = (ROOT / "ios/Config/OldNewiOS.entitlements").read_text(encoding="utf-8")
INFO = (ROOT / "ios/Config/Info.plist").read_text(encoding="utf-8")
SOURCES = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "firmware/ios/FirmwareCatalog.json").read_text(encoding="utf-8"))
COMPONENT_PLAN = (ROOT / "firmware/ios/IPSWRequiredComponents.inc").read_text(encoding="utf-8")
RANGE_DOWNLOADER = (ROOT / "firmware/ios/IPSWRangeDownload.inc").read_text(encoding="utf-8")
IPSW_TASKS = (ROOT / "firmware/ios/IPSWTasks.inc").read_text(encoding="utf-8")
IPSW_DOWNLOAD_UI = (ROOT / "firmware/ios/IPSWDownloads.inc").read_text(encoding="utf-8")
SIMULATOR_WORKFLOW = (ROOT / ".github/workflows/aarch64-simulator-host.yml").read_text(encoding="utf-8")


class AArch64AppBackendContractTests(unittest.TestCase):
    def test_xcode27_simulator_installs_the_separate_lld_formula(self):
        self.assertIn("runs-on: xcode-27", SIMULATOR_WORKFLOW)
        self.assertIn("pixman lld; do", SIMULATOR_WORKFLOW)
        self.assertIn('brew --prefix lld)/bin', SIMULATOR_WORKFLOW)
        self.assertNotIn("pixman llvm; do", SIMULATOR_WORKFLOW)

    def test_folder_picker_avoids_as_copy_hook(self):
        self.assertIn('initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen', MAIN)
        self.assertIn('FileImportFix hooks the modern asCopy initializer', MAIN)

    def test_format_two_routes_to_distinct_aarch64_backend(self):
        self.assertIn('if ([manifest[@"format"] isEqual:@2])', MAIN)
        self.assertIn('ONFModernValidateManifest(root, manifest, error)', MAIN)
        self.assertIn('BOOL modern = [manifest[@"format"] isEqual:@2] || [manifest[@"format"] isEqual:@3];', MAIN)
        self.assertIn('ONFModernArguments(folder, manifest, &error)', MAIN)
        self.assertIn('dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL)', BACKEND)
        self.assertIn('onios_aarch64_run', BACKEND)
        self.assertIn('qemu_ios_main', BACKEND)

    def test_format_three_reaches_vresearch_backend_and_keeps_display_gate(self):
        self.assertIn('if ([manifest[@"format"] isEqual:@3])', MAIN)
        self.assertIn('ONFModernValidateVResearchManifest(root, manifest, error)', MAIN)
        self.assertIn('return ONFModernVResearchArguments(root, manifest, error);', BACKEND)
        self.assertIn('#ifndef ONFW_VRESEARCH_GPU_BRIDGE_READY', BACKEND)
        self.assertIn('#if !ONFW_VRESEARCH_GPU_BRIDGE_READY', BACKEND)
        self.assertIn('vresearch101 尚未接入宿主 GPU 与显示', BACKEND)
        self.assertIn('ONFModernBackendName(NSDictionary *manifest)', BACKEND)

    def test_vresearch_profile_does_not_masquerade_as_stock_ipad7_1(self):
        route = BACKEND.split('static BOOL ONFModernValidateVResearchManifest(', 1)[1].split(
            'static NSArray<NSString *> *ONFModernVResearchArguments(', 1)[0]
        self.assertIn('@[@"name", @"osVersion", @"build", @"machine", @"board"]', route)
        self.assertIn('@"iPhone17,3": @"D47AP"', route)
        self.assertIn('@"iPad16,1": @"J410AP"', route)
        self.assertIn('[manifest[@"build"] isEqual:@"24A446"]', route)
        self.assertIn('pairedCloudOS[@"build"] isEqual:@"23E5207q"', route)
        self.assertIn('iPad7,1 / j120ap / 17.7.11 / 21H461', route)
        self.assertLess(route.index('if (!vphoneReferenceProfile)'),
                        route.index('ONFModernValidateAppleBootInputShape'))

    def test_format_three_requires_apple_boot_chain_admission(self):
        self.assertIn('ONFModernValidateAppleBootInputShape(root, manifest, error)', BACKEND)
        for role in ('AP IMG4 ticket', 'iBoot', 'iBEC', 'iBSS', 'LLB', 'DeviceTree',
                     'kernelcache', 'trust', 'root-hash', 'Data', 'buildManifest',
                     'staticTrustCache', 'systemTrustCache'):
            self.assertIn(role, BACKEND)
        self.assertIn('bootChain[@"buildIdentityVariant"]', BACKEND)
        self.assertIn('apple-root-verified', BACKEND)
        self.assertIn('owner root', BACKEND)
        self.assertIn('现代固件缺少 Apple 启动链验证收据', BACKEND)
        # A manifest-supplied verifier status is only a claim. Structural
        # validation can list the input package but cannot authorize launch.
        admission = BACKEND.split('static BOOL ONFModernValidateAppleBootInputShape(', 1)[1].split(
            'static BOOL ONFModernValidateVResearchManifest(', 1)[0]
        self.assertIn('return YES;', admission)
        self.assertIn('does not read multi-gigabyte volumes', BACKEND)
        self.assertIn('validate Image4/CMS', BACKEND)
        self.assertNotIn('ONFModernSHA256', BACKEND)
        self.assertNotIn('CC_SHA256_Update', admission)
        arguments = BACKEND.split('static NSArray<NSString *> *ONFModernVResearchArguments(', 1)[1].split(
            'static NSURL *ONFModernRuntimeVariables(', 1)[0]
        self.assertIn('当前没有可验证 vResearch 启动授权的原生验签器', arguments)
        self.assertIn('不能代替与所选 vResearch/vphone 客体和 ECID 绑定的 Apple 启动授权', arguments)
        self.assertLess(arguments.index('return nil;'), arguments.index('ONFW_VRESEARCH_GPU_BRIDGE_READY'))

    def test_j120_component_staging_pins_buildmanifest_and_keeps_source_provenance(self):
        profiles = [item for item in CATALOG["firmwares"]
                    if item.get("device") == "iPad7,1" and item.get("build") == "21H461"]
        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0]["board"], "j120ap")
        self.assertEqual(
            profiles[0]["buildManifestSHA256"],
            "199fb5de41c26d86c080b4e8e402c40309c5f42e7bda18c210451b09bcb49bf7",
        )
        self.assertIn("IPSWRangeCheckedManifestHash(manifestData, record, nil, nil)", RANGE_DOWNLOADER)
        self.assertIn(
            '199fb5de41c26d86c080b4e8e402c40309c5f42e7bda18c210451b09bcb49bf7',
            RANGE_DOWNLOADER,
        )
        self.assertIn("IPSWRangeCheckedManifestHash(manifestData, resolved, catalog, error)",
                      (ROOT / "firmware/ios/IPSWLocalStage.inc").read_text(encoding="utf-8"))
        self.assertIn('@"source":@"apple-cdn-range"', RANGE_DOWNLOADER)
        self.assertIn('@"source":@"local-ipsw"',
                      (ROOT / "firmware/ios/IPSWLocalStage.inc").read_text(encoding="utf-8"))
        self.assertIn("来源：本机导入 IPSW", IPSW_DOWNLOAD_UI)
        self.assertIn("当前页面只检查缓存文件存在和长度", IPSW_DOWNLOAD_UI)

    def test_import_digest_comparison_guards_both_json_values(self):
        comparison, _, admission = BACKEND.split('static BOOL ONFModernEqualSHA256(', 1)[1].partition(
            'static BOOL ONFModernValidateAppleBootInputShape(')
        admission = admission.split('static BOOL ONFModernValidateVResearchManifest(', 1)[0]
        for claim, role in (('verifier[@"receiptSha256"]', 'appleRootReceipt'),
                            ('ticketSha', 'apImg4Ticket')):
            self.assertIn(f'!ONFModernEqualSHA256({claim}, bootDigests[@"{role}"])', admission)
        self.assertNotIn('lowercaseString', admission)
        guard = comparison.index('return NO;')
        for value in ('claim', 'roleDigest'):
            self.assertLess(comparison.index(f'ONFModernIsSHA256({value})'), guard)
            self.assertGreater(comparison.index(f'[(NSString *){value} lowercaseString]'), guard)

    def test_apple_boot_root_claim_schema_matches_the_offline_admission_contract(self):
        from scripts.firmware.apple_boot_chain_contract import APPLE_ROOT_AUTHORIZATION

        contract_source = (ROOT / "scripts/firmware/apple_boot_chain_contract.py").read_text(encoding="utf-8")
        self.assertIn(f'@"{APPLE_ROOT_AUTHORIZATION}"', BACKEND)
        self.assertIn(f'"{APPLE_ROOT_AUTHORIZATION}"', contract_source)
        self.assertIn("validate Image4/CMS", BACKEND)

    def test_unverified_modern_guest_is_rejected_before_stikdebug_request(self):
        start = MAIN.split('- (void)start:(NSURL *)folder {', 1)[1].split(
            '\n- (void)frame {', 1)[0]
        self.assertLess(start.index('ONFModernArguments(folder, manifest, &error)'),
                        start.index('requestJITWithCompletion:'))

    def test_vresearch_nvram_copy_uses_a_complete_objective_c_message(self):
        self.assertIn(
            '![NSFileManager.defaultManager copyItemAtURL:nvramTemplate '
            'toURL:nvram error:&problem])', BACKEND)

    def test_folder_import_avoids_the_ios27_as_copy_crash(self):
        importer = MAIN.split('- (void)importFolder {', 1)[1].split(
            '\n- (void)documentPicker:', 1)[0]
        self.assertIn('initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen', importer)
        self.assertNotIn('initForOpeningContentTypes:asCopy:', importer)

    def test_unverified_modern_firmware_is_not_labelled_ready(self):
        refresh = MAIN.split('- (void)refresh {', 1)[1].split(
            '\n- (void)importFolder', 1)[0]
        self.assertIn('Apple 启动授权尚未验证 · 启动已关闭', refresh)
        self.assertIn('客体镜像已导入 · 系统启动尚未验证', refresh)

    def test_vresearch_display_validator_accepts_native_iphone_width(self):
        # The reference panel is 1290x2796; its width is not a multiple of 32.
        # Stride alignment belongs to the display backend, not this manifest gate.
        self.assertIn('long long cpus = 8, memory = 8192, tb = 1024, width = 1290, height = 2796;', BACKEND)
        self.assertNotIn('(width % 32) != 0', BACKEND)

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

    def test_device_build_checks_generated_tcg_jit_configuration(self):
        spec = importlib.util.spec_from_file_location(
            "qemu_vphone_device_builder", ROOT / "scripts/firmware/aarch64_ios_device_build.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as scratch:
            build = Path(scratch)
            (build / "config-host.h").write_text(
                "#define CONFIG_TCG 1\n", encoding="utf-8")
            (build / "aarch64-softmmu-config-target.h").write_text(
                "#define CONFIG_ARM_VIRT 1\n", encoding="utf-8")
            result = builder.verify_native_tcg_config(build)
            self.assertEqual(result["backend"], "tcg-jit")
            self.assertEqual(len(result["host_config_sha256"]), 64)
            (build / "config-host.h").write_text(
                "#define CONFIG_TCG 1\n#define CONFIG_HVF 0\n"
                "#define CONFIG_TCG_INTERPRETER 0\n", encoding="utf-8")
            self.assertEqual(builder.verify_native_tcg_config(build)["backend"], "tcg-jit")
            (build / "config-host.h").write_text(
                "#define CONFIG_TCG 1\n#define CONFIG_TCG_INTERPRETER 1\n",
                encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "native TCG JIT"):
                builder.verify_native_tcg_config(build)
            (build / "config-host.h").write_text(
                "#define CONFIG_TCG 1\n#define CONFIG_HVF 1\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "native TCG JIT"):
                builder.verify_native_tcg_config(build)
            (build / "config-host.h").write_text("#define CONFIG_HVF 1\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "no TCG support"):
                builder.verify_native_tcg_config(build)

    def test_device_runtime_driver_passes_exact_non_null_argument_count(self):
        # Keep the standalone probe's argv count aligned with its 12 arguments;
        # an off-by-one exits before entering qemu_ios_main.
        driver = (ROOT / "tests/aarch64_ios_runtime_driver.m").read_text(encoding="utf-8")
        self.assertIn("QemuMainFn run_qemu", driver)
        self.assertIn("int rc = run_qemu(12, arguments);", driver)

    def test_authored_guest_elf_uses_a_real_llvm_linker_path(self):
        source = (ROOT / "scripts/firmware/aarch64_guest_elf_contract.py").read_text(
            encoding="utf-8")
        self.assertIn("def find_lld(compiler: str)", source)
        self.assertIn("linker_script: Path = LINKER", source)
        self.assertIn('link_command = [linker, "-T", str(linker_script), "--build-id=none",', source)
        self.assertNotIn('"-fuse-ld=" + linker', source)
        self.assertIn('"linker": {"path": linker, "sha256": sha(Path(linker))}', source)
        workflow = (ROOT / ".github/workflows/aarch64-simulator-host.yml").read_text(
            encoding="utf-8")
        self.assertIn("brew --prefix lld", workflow)
        self.assertIn("Preflight guest ELF assembly and link before QEMU build", workflow)
        self.assertIn("aarch64-simulator-workflow.log", workflow)
        preflight = workflow.split(
            "- name: Preflight guest ELF assembly and link before QEMU build", 1)[1].split(
                "- name: Restore isolated AArch64 Simulator dependencies", 1)[0]
        self.assertIn("2>&1 | tee -a aarch64-simulator-workflow.log", preflight)

    def test_standalone_aarch64_workflow_checkout_and_evidence_are_self_contained(self):
        workflow = (ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8")
        job = workflow.split("  aarch64-engine-build:\n", 1)[1].split(
            "  firmware-device:\n", 1)[0]
        for path in (
            "/firmware/sources.json",
            "/scripts/firmware/vresearch101.devices.mak",
            "/scripts/firmware/aarch64_ios_device_build.py",
            "/scripts/firmware/simulator_engine.py",
            "/firmware/engine/aarch64_qemu_entry.c",
            "/firmware/dependencies.json",
            "/tests/firmware-frame-host.m",
        ):
            self.assertIn(path, job)
        self.assertIn("build/aarch64-host-bridge-contract/aarch64-host-bridge-test", job)
        self.assertNotIn("qemu-host-run.log", job)
        self.assertNotIn('test "$status" -eq 0', job)

    def test_adhoc_host_signature_carries_exact_reviewed_memory_entitlements(self):
        # Keep the debugger and two memory capabilities on the host executable
        # only, then verify the exact signed result before archiving. Embedding
        # the request does not prove the provisioning profile or live grant.
        expected = {
            "get-task-allow": True,
            "com.apple.developer.kernel.increased-memory-limit": True,
            "com.apple.developer.kernel.extended-virtual-addressing": True,
        }
        self.assertEqual(plistlib.loads(JIT_ENTITLEMENTS_FILE.read_bytes()), expected)
        self.assertIn("JIT_ENTITLEMENTS = ROOT / 'ios/Config/OldNewiOS.entitlements'", BUILDER)
        self.assertIn("EXPECTED_HOST_ENTITLEMENTS = {", BUILDER)
        self.assertIn("declared != EXPECTED_HOST_ENTITLEMENTS", BUILDER)
        self.assertIn("'--entitlements', JIT_ENTITLEMENTS, app", BUILDER)
        self.assertIn("signed_entitlements != EXPECTED_HOST_ENTITLEMENTS", BUILDER)
        self.assertIn("'provisioning_profile_authorization_verified': False", BUILDER)
        self.assertIn("'live_device_grant_verified': False", BUILDER)
        self.assertIn("run(['codesign', '--force', '--sign', '-', app/'Frameworks'/engine_name])", BUILDER)
        import re
        self.assertRegex(JIT_ENTITLEMENTS_FILE.read_text(encoding='utf-8'),
                         r'<key>get-task-allow</key>\s*<true/>')
        self.assertRegex(JIT_ENTITLEMENTS_FILE.read_text(encoding='utf-8'),
                         r'<key>com\.apple\.developer\.kernel\.increased-memory-limit</key>\s*<true/>')
        self.assertRegex(JIT_ENTITLEMENTS_FILE.read_text(encoding='utf-8'),
                         r'<key>com\.apple\.developer\.kernel\.extended-virtual-addressing</key>\s*<true/>')

    def test_signed_entitlement_reader_checks_codesign_output(self):
        spec = importlib.util.spec_from_file_location(
            "firmware_builder_for_entitlement_test", ROOT / "scripts/firmware/build.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        reviewed = {
            "get-task-allow": True,
            "com.apple.developer.kernel.increased-memory-limit": True,
            "com.apple.developer.kernel.extended-virtual-addressing": True,
        }
        self.assertEqual(builder.validate_jit_entitlements(), reviewed)
        with tempfile.TemporaryDirectory() as scratch:
            fixture_path = Path(scratch) / "entitlements.plist"
            fixture_path.write_bytes(plistlib.dumps({"get-task-allow": False}, fmt=plistlib.FMT_XML))
            with self.assertRaisesRegex(RuntimeError, "must grant exactly"):
                builder.validate_jit_entitlements(fixture_path)
            fixture_path.write_bytes(plistlib.dumps({**reviewed, "unexpected": True}, fmt=plistlib.FMT_XML))
            with self.assertRaisesRegex(RuntimeError, "must grant exactly"):
                builder.validate_jit_entitlements(fixture_path)
        plist = plistlib.dumps(reviewed, fmt=plistlib.FMT_XML)
        result = SimpleNamespace(returncode=0, stdout=b'Executable=app\\n' + plist, stderr=b'')
        with patch("subprocess.run", return_value=result) as run:
            signed = builder.read_signed_entitlements(ROOT / "OldNewFirmware.app")
        self.assertEqual(signed, reviewed)
        self.assertEqual(run.call_args.args[0][:3],
                         ["codesign", "--display", "--entitlements"])
        self.assertIn("--xml", run.call_args.args[0])

    def test_ipa_verifier_reads_the_entitlements_from_the_macho_signature(self):
        spec = importlib.util.spec_from_file_location(
            "firmware_verifier_for_entitlement_test", ROOT / "scripts/firmware/verify.py")
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        expected = {
            "get-task-allow": True,
            "com.apple.developer.kernel.increased-memory-limit": True,
            "com.apple.developer.kernel.extended-virtual-addressing": True,
        }
        entitlements = plistlib.dumps(expected, fmt=plistlib.FMT_XML)
        entitlement_blob = struct.pack(">II", 0xfade7171, len(entitlements) + 8) + entitlements
        signature = (struct.pack(">III", 0xfade0cc0, 20 + len(entitlement_blob), 1) +
                     struct.pack(">II", 5, 20) + entitlement_blob)
        header = struct.pack("<8I", 0xfeedfacf, 0x100000c, 0, 2, 2, 40, 0, 0)
        build_command = struct.pack("<6I", 0x32, 24, 2, 27 << 16, 27 << 16, 0)
        signature_command = struct.pack("<4I", 0x1d, 16, 96, len(signature))
        image = header + build_command + signature_command + bytes(96 - 72) + signature
        image_report = verifier.inspect_macho(image)
        signed = verifier.embedded_entitlements(image, image_report)
        self.assertEqual(signed, expected)
        verifier_source = (ROOT / "scripts/firmware/verify.py").read_text(encoding="utf-8")
        self.assertIn("host_debugger_attach_permitted", verifier_source)
        self.assertNotIn("host_debugger_attached", verifier_source)
        self.assertIn("host_signature_entitlements != REQUIRED_HOST_ENTITLEMENTS", verifier_source)
        self.assertIn("provisioning_profile_authorization_verified", verifier_source)
        self.assertIn("live_device_grant_verified", verifier_source)

    def test_verifier_checks_kernarium_framework_members_hash_and_skip_policy(self):
        spec = importlib.util.spec_from_file_location(
            "firmware_verifier_for_kernarium_test", ROOT / "scripts/firmware/verify.py")
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        root = "Payload/OldNewFirmware.app/"
        declaration = "Frameworks/KRuntime_6_18_4K.framework"
        dependencies = (
            "@rpath/MesaEGL.framework/MesaEGL",
            "@rpath/MesaGallium.framework/MesaGallium",
            "@rpath/KosmicKrisp.framework/KosmicKrisp",
        )

        def framework_binary(export=None, dylib_dependencies=()):
            commands = [struct.pack("<6I", 0x32, 24, 2, 26 << 16, 27 << 16, 0)]
            for dependency in dylib_dependencies:
                encoded = dependency.encode() + b"\0"
                command_length = 24 + len(encoded) + (-len(encoded) % 4)
                commands.append(struct.pack("<6I", 0x0c, command_length, 24, 0, 0, 0) +
                                encoded + bytes(command_length - 24 - len(encoded)))
            strings = b"\0" + (export.encode() + b"\0" if export else b"")
            symbol_data = b""
            if export:
                symbol_offset = 32 + sum(map(len, commands)) + 24 + 16
                string_offset = symbol_offset + 16
                commands.append(struct.pack(
                    "<6I", 0x2, 24, symbol_offset, 1, string_offset, len(strings)))
                symbol_data = struct.pack("<IBBHQ", 1, 0x0f, 1, 0, 0) + strings
            signature = struct.pack(">III", 0xfade0cc0, 12, 0)
            command_size = sum(map(len, commands)) + 16
            signature_offset = 32 + command_size + len(symbol_data)
            commands.append(struct.pack("<4I", 0x1d, 16, signature_offset, len(signature)))
            header = struct.pack("<8I", 0xfeedfacf, 0x100000c, 0, 6,
                                 len(commands), command_size, 0, 0)
            return header + b"".join(commands) + symbol_data + signature

        members = {}
        framework_receipts = {}
        for name, identifier in verifier.KERNARIUM_FRAMEWORK_IDENTIFIERS.items():
            resource = "Frameworks/" + name + ".framework"
            binary_member = root + resource + "/" + name
            info_member = root + resource + "/Info.plist"
            binary = framework_binary(
                "_kernarium_runtime_get_api_v28" if name == "KRuntime_6_18_4K" else None,
                dependencies if name == "KRuntime_6_18_4K" else (),
            )
            members[binary_member] = binary
            members[info_member] = plistlib.dumps({
                "CFBundleExecutable": name,
                "CFBundleIdentifier": identifier,
            }, fmt=plistlib.FMT_XML)
            framework_receipts[name] = {
                "resource": resource,
                "binary_sha256": hashlib.sha256(binary).hexdigest(),
            }

        package_prefix = root + "KernariumLinux/"
        package_manifest = {
            "format": 4,
            "packageMode": "compact-image-boot",
            "backend": "kernarium-linux-ikernel",
            "externalPackage": True,
            "linuxRootfs": "linux-rootfs.erofs",
            "rootfsSHA256": "",
            "dataDisk": "linux-data.img",
            "overlayIncluded": False,
            "artifacts": {},
        }
        package_payloads = {
            "linux-rootfs.erofs": b"rootfs-image",
            "ikernel": b"static-ikernel",
            "fwprep": b"static-fwprep",
        }
        package_manifest["rootfsSHA256"] = hashlib.sha256(
            package_payloads["linux-rootfs.erofs"]).hexdigest()
        package_manifest["artifacts"] = {
            "linuxRootfsSha256": hashlib.sha256(package_payloads["linux-rootfs.erofs"]).hexdigest(),
            "ikernelSha256": hashlib.sha256(package_payloads["ikernel"]).hexdigest(),
            "fwprepSha256": hashlib.sha256(package_payloads["fwprep"]).hexdigest(),
        }
        manifest_bytes = (json.dumps(package_manifest, sort_keys=True) + "\n").encode()
        package_receipt = {
            "schema": 1,
            "package_mode": "compact-image-boot",
            "delivery": {
                "ipa_embed_limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
                "data_disk_precreated_by_package": False,
            },
            "package_budget": {
                "transfer_bytes": 0,
                "limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
            },
            "source_pins": {
                "kernarium": {"commit": SOURCES["ios_userspace"]["kernarium"]["commit"]},
                "ikernel_and_fwprep": {"commit": SOURCES["ios_userspace"]["ikernel"]["commit"]},
            },
            "guest_execution_proven": False,
            "ios_userspace_boot_proven": False,
            "guest_signature_verification": False,
            "apple_boot_authorization_required": False,
            "springboard_visible": False,
            "signature_policy": "skipped-idroid-parity",
        }
        receipt_bytes = b""
        package_payloads["firmware.json"] = manifest_bytes
        package_payloads["manifest.json"] = manifest_bytes
        package_payloads["receipt.json"] = b""
        package_payloads["linux-rootfs-receipt.json"] = b""
        for relative, data in package_payloads.items():
            if relative not in ("receipt.json", "linux-rootfs-receipt.json"):
                members[package_prefix + relative] = data
        for _ in range(5):
            receipt_bytes = (json.dumps(package_receipt, sort_keys=True) + "\n").encode()
            package_payloads["receipt.json"] = receipt_bytes
            package_payloads["linux-rootfs-receipt.json"] = receipt_bytes
            package_bytes = sum(len(data) for data in package_payloads.values())
            if package_receipt["package_budget"]["transfer_bytes"] == package_bytes:
                break
            package_receipt["package_budget"]["transfer_bytes"] = package_bytes
        else:
            self.fail("synthetic compact receipt budget did not stabilize")
        package_files = {
            relative: hashlib.sha256(data).hexdigest()
            for relative, data in package_payloads.items()
        }
        package_sha = hashlib.sha256(
            "".join(f"{path} {digest}\n" for path, digest in sorted(package_files.items())).encode()
        ).hexdigest()
        for relative, data in package_payloads.items():
            members[package_prefix + relative] = data

        backend = {
            "runtime": "Kernarium Linux + iDroid ikernel",
            "framework": declaration,
            "framework_sha256": framework_receipts["KRuntime_6_18_4K"]["binary_sha256"],
            "frameworks": framework_receipts,
            "compact_package": {
                "resource": "KernariumLinux",
                "sha256": package_sha,
                "files": package_files,
                "bytes": package_bytes,
                "limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
                "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "receipt_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
            },
            "kernarium_commit": SOURCES["ios_userspace"]["kernarium"]["commit"],
            "ikernel_commit": SOURCES["ios_userspace"]["ikernel"]["commit"],
            "android_guest": False,
            "guest_signature_verification": False,
            "apple_boot_authorization_required": False,
            "signature_policy": "skipped-idroid-parity",
            "guest_execution_proven": False,
            "ios_launchd_proven": False,
            "springboard_proven": False,
        }
        result = verifier.validate_ios_userspace_backend(
            backend, list(members), members.__getitem__, root, SOURCES)
        self.assertEqual(result["binary_sha256"], framework_receipts["KRuntime_6_18_4K"]["binary_sha256"])
        self.assertEqual(result["binary"]["exports"], ["_kernarium_runtime_get_api_v28"])
        self.assertEqual(set(result["frameworks"]), set(verifier.KERNARIUM_FRAMEWORK_IDENTIFIERS))
        self.assertEqual(result["compact_package"]["bytes"], package_bytes)
        self.assertEqual(result["signature_policy"], "skipped-idroid-parity")
        self.assertIn("run(['codesign', '--force', '--sign', '-', destination])", BUILDER)
        self.assertIn("shutil.copytree(kernarium_linux_input['package'], package_destination)", BUILDER)
        self.assertLess(
            BUILDER.index("kernarium_linux_input['staged_binary_sha256']"),
            BUILDER.index("'framework_sha256':"))

        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verifier.validate_ios_userspace_backend(
                {**backend, "frameworks": {
                    **framework_receipts,
                    "KRuntime_6_18_4K": {
                        **framework_receipts["KRuntime_6_18_4K"],
                        "binary_sha256": "0" * 64,
                    },
                }},
                list(members), members.__getitem__, root, SOURCES)
        extra = dict(members)
        extra[root + "Frameworks/KRuntime_Android_6_18_4K.framework/Info.plist"] = members[
            root + "Frameworks/KRuntime_6_18_4K.framework/Info.plist"]
        with self.assertRaisesRegex(ValueError, "Undeclared Kernarium framework"):
            verifier.validate_ios_userspace_backend(
                backend, list(extra), extra.__getitem__, root, SOURCES)
        disabled = {
            "runtime": None,
            "framework": None,
            "framework_sha256": None,
            "frameworks": None,
            "compact_package": None,
            "kernarium_commit": None,
            "ikernel_commit": None,
            "android_guest": False,
            "guest_signature_verification": None,
            "apple_boot_authorization_required": None,
            "signature_policy": None,
            "guest_execution_proven": False,
            "ios_launchd_proven": False,
            "springboard_proven": False,
        }
        self.assertIsNone(verifier.validate_ios_userspace_backend(
            disabled, [], {}.__getitem__, root, SOURCES))
        with self.assertRaisesRegex(ValueError, "Undeclared Kernarium framework"):
            verifier.validate_ios_userspace_backend(
                disabled, list(extra), extra.__getitem__, root, SOURCES)

    def test_stikdebug_url_is_only_a_request_and_checks_attachment(self):
        self.assertIn('get-task-allow', JIT_HANDSHAKE)
        self.assertIn('csops(getpid(), ONFCSOpsStatus', JIT_HANDSHAKE)
        self.assertIn('ONFCSFlagDebugged', JIT_HANDSHAKE)
        self.assertIn('KERN_PROC_PID', JIT_HANDSHAKE)
        for item in ('bundle-id', 'pid', 'script-data', 'script-name'):
            self.assertIn(f'queryItemWithName:@"{item}"', JIT_HANDSHAKE)
        self.assertIn('ONFStikDebugScriptResource = @"idroidmony-jit"', JIT_HANDSHAKE)
        self.assertIn('ONFStikDebugFallbackScriptName = @"universal.js"', JIT_HANDSHAKE)
        self.assertIn('pathForResource:ONFStikDebugScriptResource ofType:@"js"', JIT_HANDSHAKE)
        self.assertIn('stringByReplacingOccurrencesOfString:@"+" withString:@"-"', JIT_HANDSHAKE)
        self.assertIn('stringByReplacingOccurrencesOfString:@"/" withString:@"_"', JIT_HANDSHAKE)
        self.assertIn('stringByReplacingOccurrencesOfString:@"=" withString:@""', JIT_HANDSHAKE)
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
        self.assertIn('<string>stikjit</string>', INFO)
        self.assertIn("shutil.copy2(ROOT/'firmware/ios/idroidmony-jit.js', app/'idroidmony-jit.js')", BUILDER)
        self.assertIn("'LSApplicationQueriesSchemes': ['stikdebug', 'stikjit']", BUILDER)

    def test_bundled_jit_script_uses_bulk_prepare_and_fails_fast(self):
        self.assertIn('BULK_ADDRESS_LIMIT = 0x1000000000n', JIT_SCRIPT)
        self.assertIn('prepare_memory_region(Number(at), Number(size))', JIT_SCRIPT)
        self.assertIn('above-9-hex-limit', JIT_SCRIPT)
        self.assertNotIn("send_command('M' + page", JIT_SCRIPT)
        self.assertIn('immediate === 0x69n', JIT_SCRIPT)
        self.assertIn('immediate === 0xf00dn', JIT_SCRIPT)
        self.assertIn('legacy declined', JIT_SCRIPT)
        self.assertIn('universal allocation declined', JIT_SCRIPT)
        self.assertIn('prepare(at, size)', JIT_SCRIPT)
        self.assertIn("const response = send_command('D')", JIT_SCRIPT)
        self.assertIn("if (!/^OK$/i.test(response || ''))", JIT_SCRIPT)
        self.assertIn('debugger detach was not confirmed', JIT_SCRIPT)
        self.assertIn('detach retry failed', JIT_SCRIPT)

    def test_idroidmony_low_jit_patch_pins_low_region_and_direct_universal_prepare(self):
        for token in (
            'onf_jit_alias_low',
            'vm_region_recurse_64',
            'VM_REGION_SUBMAP_INFO_COUNT_64',
            'if (info.is_submap)',
            'depth++',
            '[JIT-LOW] remap candidate=',
            'VM_FLAGS_FIXED',
            'ONF_JIT_LOW_END',
            '-    uint64_t own = ask_universal(1, 0, n)',
            '+    uint64_t u = ask_universal(1, at, n)',
        ):
            self.assertIn(token, JIT_PATCH)
        self.assertNotIn('mach/mach_vm.h', JIT_PATCH)
        self.assertNotIn('mach_vm_region', JIT_PATCH)

    def test_qemu_readiness_follows_real_tcg_region_protocol(self):
        self.assertIn('brk #0xf00d', JIT_PATCHER)
        self.assertIn('break_detach_jit_debugger();', JIT_PATCHER)
        self.assertIn('tcg_region_initial_alloc__locked(&tcg_init_ctx);', JIT_PATCHER)
        self.assertIn('qemu_ios_jit_regions_ready', JIT_PATCHER)
        for marker in (
            '"prepare breakpoint returned"', '"detach breakpoint returned"',
            '"TCG initial region allocation completed"'):
            self.assertIn(marker, JIT_PATCHER)
        self.assertIn('onios_aarch64_host_state(qemu_ios_host) != ONIOS_AARCH64_HOST_READY', QEMU_ENTRY)
        self.assertLess(QEMU_ENTRY.index('onios_aarch64_host_state(qemu_ios_host) != ONIOS_AARCH64_HOST_READY'),
                        QEMU_ENTRY.index('status = qemu_main_loop();'))

    def test_stikjit_patcher_supports_qemu_vphone_split_wx_region(self):
        patcher_path = ROOT / "scripts/firmware/patch_qemu_stikjit_universal.py"
        spec = importlib.util.spec_from_file_location("vphone_stikjit_patcher", patcher_path)
        patcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(patcher)
        fixture = (
            '#include "host/cpuinfo.h"\n'
            'static void tcg_region_init(void) {\n'
            '    tcg_region_initial_alloc__locked(&tcg_init_ctx);\n'
            '}\n')
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "region.c"
            source.write_text(fixture, encoding="utf-8")
            report = patcher.patch(source)
            patched = source.read_text(encoding="utf-8")
            idempotent = patcher.patch(source)
        self.assertEqual(report["patch_mode"], "qemu-vphone-darwin-splitwx")
        self.assertTrue(report["ready_callback_present"])
        self.assertTrue(report["stikdebug_breakpoints_present"])
        self.assertFalse(report["stikdebug_breakpoints_absent"])
        self.assertTrue(report["detach_call_present"])
        self.assertIn("tcg_splitwx_to_rx(region.start_aligned)", patched)
        self.assertIn("region.total_size", patched)
        startup = patched.split("static void tcg_region_init", 1)[1]
        self.assertLess(startup.index("qemu_ios_prepare_jit_region("),
                        startup.index("qemu_ios_detach_jit_debugger();"))
        self.assertLess(startup.index("qemu_ios_detach_jit_debugger();"),
                        startup.index("qemu_ios_jit_regions_ready();"))
        self.assertFalse(idempotent["changed"])

    def test_simulator_tcg_jit_does_not_issue_stikdebug_breakpoints(self):
        patcher_path = ROOT / "scripts/firmware/patch_qemu_stikjit_universal.py"
        spec = importlib.util.spec_from_file_location("vphone_sim_jit_patcher", patcher_path)
        patcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(patcher)
        fixture = (
            '#include "host/cpuinfo.h"\n'
            'static void tcg_region_init(void) {\n'
            '    tcg_region_initial_alloc__locked(&tcg_init_ctx);\n'
            '}\n')
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "region.c"
            source.write_text(fixture, encoding="utf-8")
            report = patcher.patch(source, host_kind="simulator")
            patched = source.read_text(encoding="utf-8")
            idempotent = patcher.patch(source, host_kind="simulator")
        self.assertEqual(report["patch_mode"], "qemu-vphone-simulator-native-jit")
        self.assertTrue(report["ready_callback_present"])
        self.assertFalse(report["detach_call_present"])
        self.assertTrue(report["stikdebug_breakpoints_absent"])
        self.assertFalse(report["stikdebug_breakpoints_present"])
        self.assertNotIn("brk #0xf00d", patched)
        self.assertIn("qemu_ios_jit_regions_ready();", patched)
        self.assertFalse(idempotent["changed"])

    def test_embedded_semihost_bridge_accepts_qemu_vphone_10_source_anchors(self):
        spec = importlib.util.spec_from_file_location(
            "qemu_vphone_device_builder", ROOT / "scripts/firmware/aarch64_ios_device_build.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch)
            files = {
                "accel/tcg/cpu-exec.c": (
                    '#include "internal-common.h"\n'
                    '    qemu_thread_jit_execute();\n'
                    '    ret = tcg_qemu_tb_exec(cpu_env(cpu), tb_ptr);\n'),
                "semihosting/syscalls.c": (
                    '#include "semihosting/syscalls.h"\n'
                    '    ret = qemu_semihosting_console_write(ptr, len);\n'
                    '    unlock_user(ptr, buf, 0);\n'),
                "semihosting/arm-compat-semi.c": (
                    '#include "semihosting/syscalls.h"\n'
                    '        gdb_exit(ret);\n        exit(ret);\n'),
                "hw/char/pl011.c": (
                    '#include "trace.h"\n'
                    '    qemu_chr_fe_write_all(&s->chr, &data, 1);\n'),
            }
            for relative, content in files.items():
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            evidence = source / "evidence"
            evidence.mkdir()
            report = builder.patch_embedded_semihost_exit(source, evidence)
            self.assertEqual(report["start_hook"], "qemu_ios_guest_started_cpu")
            self.assertIn("qemu_system_shutdown_request_with_code(",
                          (source / "semihosting/arm-compat-semi.c").read_text(encoding="utf-8"))
            self.assertIn("qemu_ios_guest_serial(data)",
                          (source / "hw/char/pl011.c").read_text(encoding="utf-8"))
            patched_semihost = (source / "semihosting/arm-compat-semi.c").read_text(
                encoding="utf-8")
            self.assertNotIn("\n#else\n", patched_semihost)
            self.assertIn('#include "semihosting/syscalls.h"\n'
                          '#include "system/runstate.h"', patched_semihost)

    def test_vphone_device_build_selects_jit_bootstrap_by_host_kind(self):
        builder = (ROOT / "scripts/firmware/aarch64_ios_device_build.py").read_text(
            encoding="utf-8")
        self.assertIn('"--host-kind", target_kind', builder)
        driver = (ROOT / "tests/aarch64_ios_app_driver.m").read_text(encoding="utf-8")
        self.assertIn(".translator_uses_jit = true", driver)
        self.assertIn(".jit_ready = false", driver)
        self.assertIn(".full_system = true", driver)
        self.assertNotIn("onios_aarch64_host_load_elf", driver)
        self.assertIn("HostExpectedTransitions()", driver)
        self.assertIn('dlsym(handle, "qemu_ios_ui_touch")', driver)
        self.assertIn('"virtio-multitouch-device"', driver)
        self.assertIn('"-device", "ramfb"', driver)
        self.assertIn('"virtio-mmio.force-legacy=false"', driver)
        self.assertIn('@"guest_touch_verified"', driver)
        self.assertIn('@"ABCTD"', driver)
        qemu_cleanup = driver.split("int status = runQemu(", 1)[1].split(
            "static void HostFinish(", 1)[0]
        self.assertIn("qemu_cleanup() can leave a halted MTTCG vCPU", qemu_cleanup)
        self.assertNotIn("dlclose(handle)", qemu_cleanup)

    def test_modern_backend_keeps_engine_image_mapped_without_quiescence_api(self):
        backend = BACKEND
        execute = backend.rsplit("- (void)executeOnVMThread", 1)[1]
        cleanup = execute.split("void (^stopped)", 1)[0]
        self.assertIn("qemu_ios_main() has returned", cleanup)
        self.assertIn("image mapped", cleanup)
        self.assertNotIn("dlclose(_session->handle)", cleanup)
        self.assertIn("if (_session->handle) dlclose(_session->handle);", backend.split(
            "failed:", 1)[1].split("// Kept as a named C entry", 1)[0])

    def test_guest_milestones_are_ordered_and_separate_from_cpu_running(self):
        for name in (
            "ONIOS_AARCH64_GUEST_BOOT_HANDOFF",
            "ONIOS_AARCH64_GUEST_XNU_STARTED",
            "ONIOS_AARCH64_GUEST_LAUNCHD_STARTED",
            "ONIOS_AARCH64_GUEST_SPRINGBOARD_VISIBLE",
            "ONIOS_AARCH64_GUEST_TOUCH_CONSUMED",
        ):
            self.assertIn(name, HOST_BRIDGE_HEADER)
        self.assertIn("onios_aarch64_host_note_milestone", HOST_BRIDGE_HEADER)
        self.assertIn("Events must be emitted exactly in enum", HOST_BRIDGE_HEADER)
        self.assertIn("const unsigned expected", HOST_BRIDGE_SOURCE)
        self.assertIn("host->state != ONIOS_AARCH64_HOST_RUNNING", HOST_BRIDGE_SOURCE)
        self.assertIn("transition(host, ONIOS_AARCH64_HOST_FAILED)", HOST_BRIDGE_SOURCE)
        self.assertIn("qemu_ios_guest_milestone", QEMU_ENTRY)
        self.assertIn("onios_aarch64_host_note_milestone(qemu_ios_host", QEMU_ENTRY)
        self.assertIn("ONFModernGuestMilestone", BACKEND)
        self.assertIn('name = "springboard-visible"', BACKEND)
        self.assertIn('name = "guest-touch-consumed"', BACKEND)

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
        self.assertIn('debuggerAttached = modern || linuxUserspace;', simulator)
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

    def test_modern_qemu_pin_and_device_build_select_the_vresearch101_apple_machine(self):
        modern_qemu = SOURCES["modern_aarch64_qemu"]
        self.assertEqual(modern_qemu["repository"], "https://github.com/YahiaAngelo/qemu-vphone.git")
        self.assertEqual(modern_qemu["commit"], "9b73f1542ce55f7e14e933efb3cdd7079621731d")
        self.assertEqual(modern_qemu["machine"], "vresearch101")
        self.assertEqual(modern_qemu["cpu_model"], "apple-gxf")
        self.assertIn('MODERN_QEMU_COMMIT = MODERN_QEMU_LOCK["commit"]',
                      (ROOT / "scripts/firmware/aarch64_ios_device_build.py").read_text(encoding="utf-8"))
        device_builder = (ROOT / "scripts/firmware/aarch64_ios_device_build.py").read_text(encoding="utf-8")
        self.assertIn("--with-devices-arm=onfw-vresearch101", device_builder)
        self.assertIn("--with-devices-aarch64=onfw-vresearch101", device_builder)
        self.assertIn("CONFIG_VRESEARCH101=y", (ROOT / "scripts/firmware/vresearch101.devices.mak").read_text(encoding="utf-8"))
        engine_builder = (ROOT / "scripts/firmware/aarch64_engine_build.py").read_text(encoding="utf-8")
        self.assertIn("'guest_machine': MODERN_QEMU_LOCK['machine']", engine_builder)

    def test_catalog_model_names_and_boards_match_the_vphone_reference_ipsws(self):
        by_profile = {item.get("profile"): item for item in CATALOG["firmwares"]}
        mini26 = by_profile["ipados-26.5.2-23F84"]
        mini27 = by_profile["ipados-27.0.1-24A446"]
        iphone27 = by_profile["ios-27.0.1-24A446"]
        self.assertEqual((mini26["device"], mini26["name"], mini26["board"]),
                         ("iPad16,1", "iPad mini (A17 Pro, WiFi)", "J410AP"))
        self.assertEqual(mini26["size"], 10_649_108_246)
        self.assertEqual(mini26["sha256"], "53d62b1c145b5aa337111fe7932dea64839b4910f2b9539368e45310c80959ac")
        self.assertEqual((mini27["device"], mini27["name"], mini27["board"]),
                         ("iPad16,1", "iPad mini (A17 Pro, WiFi)", "J410AP"))
        self.assertEqual(mini27["size"], 11_759_417_454)
        self.assertEqual(mini27["sha256"], "8279171abaa2627899cc25d120cbb5d52a985c81a00396a4d202703c45fca8c9")
        self.assertEqual((iphone27["device"], iphone27["name"], iphone27["board"]),
                         ("iPhone17,3", "iPhone 16", "D47AP"))
        self.assertNotIn("iPad17,3", {item["device"] for item in CATALOG["firmwares"]})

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
            'bootable', 'Personalize', 'decryption, ESP generation',
            'IPSWRangeAEAMetadata', 'aeaMetadataFile',
        ):
            self.assertIn(fragment, RANGE_DOWNLOADER)
        self.assertIn('range-fetching', IPSW_TASKS)
        self.assertIn('beginComponentDownload:item', IPSW_TASKS)
        self.assertIn('此系统暂不能启动', IPSW_DOWNLOAD_UI)
        self.assertIn('继续补齐官方组件', IPSW_DOWNLOAD_UI)
        self.assertIn('无需手工准备文件', IPSW_DOWNLOAD_UI)
        self.assertNotIn('导入并组装已准备的五件套', IPSW_DOWNLOAD_UI)
        self.assertNotIn('choosePreparedInputs', IPSW_DOWNLOAD_UI)
        self.assertNotIn('ONFModernCreateGuestPackage(readable, record, &problem)', IPSW_DOWNLOAD_UI)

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

    def test_generic_format_two_display_path_does_not_require_apple_gpu_bridge(self):
        generic = BACKEND.split('static NSArray<NSString *> *ONFModernQEMUArguments', 1)[1].split(
            'static NSArray<NSString *> *ONFModernArguments(', 1)[0]
        self.assertIn('virt,virtualization=off,secure=off,gic-version=3', generic)
        self.assertIn('ramfb', generic)
        self.assertIn('virtio-multitouch-device', generic)
        self.assertNotIn('ONFW_VRESEARCH_GPU_BRIDGE_READY', generic)

    def test_modern_vcpu_count_uses_multiple_host_scheduled_workers(self):
        self.assertIn('manifest[@"vcpuCount"]', BACKEND)
        self.assertIn('ONFModernReadInteger(manifest[@"vcpuCount"], 1, 8, NULL)', BACKEND)
        self.assertIn('NSProcessInfo.processInfo.activeProcessorCount', BACKEND)
        self.assertIn('MIN(hostCPUs, 4LL)', BACKEND)
        self.assertIn('thread=multi,tb-size=%lld', BACKEND)
        self.assertIn('"-smp", [NSString stringWithFormat:@"%lld", vcpuCount]', BACKEND)
        self.assertNotIn('"-smp", @"1"', BACKEND)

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
        pause = UI_SOURCE.split('static void qemu_ui_pause_bh(', 1)[1].split(
            'int qemu_ios_ui_pause(', 1)[0]
        resume = UI_SOURCE.split('static void qemu_ui_resume_bh(', 1)[1].split(
            'int qemu_ios_ui_resume(', 1)[0]
        self.assertIn('runstate_is_running()', pause)
        self.assertIn('vm_stop(RUN_STATE_PAUSED)', pause)
        self.assertIn('qemu_ui_schedule(qemu_ui_pause_bh, NULL)', UI_SOURCE)
        self.assertIn('runstate_check(RUN_STATE_PAUSED)', resume)
        self.assertIn('vm_resume(RUN_STATE_RUNNING)', resume)
        self.assertIn('qemu_ui_schedule(qemu_ui_resume_bh, NULL)', UI_SOURCE)
        self.assertIn('qemu_ios_ui_shutdown', BACKEND)
        self.assertIn('self.modernBackend shutdown', MAIN)
        self.assertIn('buttonHandler', SKIN)

    def test_runstate_callbacks_are_serialized_with_ui_teardown(self):
        schedule = UI_SOURCE.split('static int qemu_ui_schedule(', 1)[1].split(
            'int qemu_ios_ui_attach(', 1)[0]
        detach = UI_SOURCE.split('void qemu_ios_ui_detach(', 1)[1].split(
            'int qemu_ios_ui_display_info(', 1)[0]
        self.assertIn('pthread_mutex_lock(&session_lock)', schedule)
        self.assertIn('if (!session_active)', schedule)
        self.assertIn('aio_bh_new(context, qemu_ui_drain_bh, NULL)', schedule)
        self.assertIn('request_tail->next = request', schedule)
        self.assertIn('qemu_bh_schedule(request_bh)', schedule)
        self.assertIn('pthread_mutex_unlock(&session_lock)', schedule)
        self.assertLess(detach.index('session_active = false'), detach.index('unregister_displaychangelistener'))
        self.assertLess(detach.index('unregister_displaychangelistener'), detach.index('onios_aarch64_frame_snapshot_destroy'))
        self.assertIn('(void)opaque;', UI_SOURCE.split('static void qemu_ui_pause_bh(', 1)[1].split(
            'int qemu_ios_ui_pause(', 1)[0])
        self.assertIn('(void)opaque;', UI_SOURCE.split('static void qemu_ui_resume_bh(', 1)[1].split(
            'int qemu_ios_ui_resume(', 1)[0])

    def test_optional_dylib_embedding_and_proof_boundary_are_explicit(self):
        self.assertIn('OLDNEW_AARCH64_DYLIB', BUILDER)
        self.assertIn('Frameworks/libAArch64System.dylib', BUILDER)
        self.assertIn('guest_execution_proven', BUILDER)
        self.assertIn('ios_boot_proven', BUILDER)
        self.assertIn('false', BUILDER)


if __name__ == "__main__":
    unittest.main()
