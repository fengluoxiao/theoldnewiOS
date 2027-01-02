#!/usr/bin/env python3
"""Source contract for the Android-free generic Kernarium Linux adapter."""

import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
HEADER = (ROOT / "firmware/ios/KernariumLinuxRuntime.h").read_text(encoding="utf-8")
ADAPTER = (ROOT / "firmware/ios/KernariumLinuxRuntime.mm").read_text(encoding="utf-8")
PACKAGE = (ROOT / "firmware/ios/KernariumLinuxPackage.inc").read_text(encoding="utf-8")
APPLE_INPUTS = (ROOT / "firmware/ios/KernariumLinuxAppleInputs.inc").read_text(encoding="utf-8")
MAIN = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")
MODERN = (ROOT / "firmware/ios/ModernFirmwareBackend.inc").read_text(encoding="utf-8")
REQUIRED = (ROOT / "firmware/ios/IPSWRequiredComponents.inc").read_text(encoding="utf-8")
RANGE = (ROOT / "firmware/ios/IPSWRangeDownload.inc").read_text(encoding="utf-8")
TASKS = (ROOT / "firmware/ios/IPSWTasks.inc").read_text(encoding="utf-8")
DIAGNOSTICS = (ROOT / "firmware/ios/Diagnostics.inc").read_text(encoding="utf-8")
RUNTIME_LOG = (ROOT / "firmware/ios/RuntimeLog.inc").read_text(encoding="utf-8")
ROOTFS_BUILDER = (ROOT / "scripts/firmware/kernarium_linux_rootfs.py").read_text(encoding="utf-8")
LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))


class KernariumLinuxRuntimeContractTests(unittest.TestCase):
    def test_explicit_linux_only_paths_and_configuration(self) -> None:
        for token in (
            "ONFKernariumLinuxRuntimeConfiguration",
            "rootfsURL",
            "overlayURL",
            "guestMemoryMiB",
            "guestProcessorCount",
            "ONFMakeKernariumLinuxRuntime",
        ):
            self.assertIn(token, HEADER)
        self.assertIn("KERNARIUM_RUNTIME_GUEST_LINUX", ADAPTER)
        self.assertIn("request.rootfs_path = rootfsPath", ADAPTER)
        self.assertIn("request.overlay_path = overlayPath", ADAPTER)
        self.assertNotIn("KERNARIUM_RUNTIME_GUEST_ANDROID", ADAPTER)
        self.assertNotIn("android_", ADAPTER)

    def test_linux_device_prepares_and_selects_jit_without_gadgets_fallback(self) -> None:
        self.assertIn("kernarium_runtime_loader_prepare_jit(", ADAPTER)
        self.assertIn("kernarium_runtime_loader_jit_matches_prepared(", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_JIT_READY", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_ENGINE_JIT", ADAPTER)
        self.assertIn("未启动客体，未回退 Gadgets", ADAPTER)
        self.assertLess(
            ADAPTER.index('LinuxRuntimeLog("loader run returned status=%d", status);'),
            ADAPTER.index("_jitReady.store(false);", ADAPTER.index(
                'LinuxRuntimeLog("loader run returned status=%d", status);')),
        )
        self.assertIn("Kernarium Linux JIT", MAIN)
        self.assertIn("StikDebug prepare/detach", MAIN)
        self.assertIn("linuxUserspace", MAIN)
        self.assertIn("configuration.idroidmonyGuestGPUPayloadVerified = idroidmonyLinux &&", MAIN)
        self.assertIn("self.guestGPUPayloadVerified = idroidmonyLinux &&", MAIN)

    def test_linux_idroid_defaults_to_four_gib_guest_ram_and_four_vcpus(self) -> None:
        self.assertIn("long long memory = 4096, processors = 4", PACKAGE)
        self.assertIn('manifest[@"memoryMiB"] ?: @4096', PACKAGE)
        self.assertIn('manifest[@"vcpuCount"] ?: @4', PACKAGE)
        self.assertEqual(ROOTFS_BUILDER.count('"memoryMiB": 4096'), 2)
        self.assertEqual(ROOTFS_BUILDER.count('"vcpuCount": 4'), 2)
        self.assertNotIn('"vcpuCount": 2', ROOTFS_BUILDER)
        self.assertIn("self.linuxGuestMemoryMiB = 4096;", MAIN)

    def test_format_four_uses_kernarium_instead_of_qemu(self) -> None:
        self.assertIn("ONFMakeKernariumLinuxRuntime(configuration, &error)", MAIN)
        self.assertIn("arguments = [NSMutableArray array];", MAIN)
        self.assertIn("// No QEMU arguments", MAIN)
        self.assertNotIn("qemu", ADAPTER.lower())

    def test_linux_backend_branch_is_guarded_and_preprocessor_balanced(self) -> None:
        self.assertIn(
            "        [self runtimeChrome];\n"
            "#if defined(ONF_ENABLE_KERNARIUM_LINUX)\n"
            "    } else if (linuxUserspace) {",
            MAIN,
        )
        conditional_stack = []
        for line_number, line in enumerate(MAIN.splitlines(), start=1):
            directive = line.strip()
            if re.match(r"#\s*(?:if|ifdef|ifndef)\b", directive):
                conditional_stack.append(line_number)
            elif re.match(r"#\s*endif\b", directive):
                self.assertTrue(
                    conditional_stack,
                    f"orphan #endif at firmware/ios/main.m:{line_number}",
                )
                conditional_stack.pop()
        self.assertEqual(conditional_stack, [])

    def test_paths_must_be_regular_rootfs_and_writable_overlay_without_full_compare(self) -> None:
        self.assertIn("NSURLIsRegularFileKey", ADAPTER)
        self.assertIn("NSURLFileSizeKey", ADAPTER)
        self.assertIn("isReadableFileAtPath:rootfs.path", ADAPTER)
        self.assertIn("isWritableFileAtPath:overlay.path", ADAPTER)
        self.assertIn("BOOL SameFile(NSURL *firstURL, NSURL *secondURL)", ADAPTER)
        self.assertIn("first.st_dev == second.st_dev && first.st_ino == second.st_ino", ADAPTER)
        self.assertNotIn("contentsEqualAtPath", ADAPTER)
        self.assertIn("rootfsURL", HEADER)
        self.assertIn("overlayURL", HEADER)

    def test_uses_shared_host_runtime_lifecycle_and_multitouch_contract(self) -> None:
        self.assertIn("<ONFGuestRuntimeBackend>", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_TOUCH_CONTACTS", ADAPTER)
        self.assertIn("stats.presented_frames > self->_lastPresented", ADAPTER)
        self.assertIn("kernarium_runtime_loader_request_stop()", ADAPTER)
        self.assertIn("kernarium_runtime_loader_quiesce_resident", ADAPTER)

    def test_panel_touch_socket_writes_on_bounded_background_queue(self) -> None:
        panel = (ROOT / "firmware/ios/IKernelPanelBridge.mm").read_text(encoding="utf-8")
        queued, writer = panel.split("- (BOOL)sendTouchSlot:", 1)[1].split("- (void)drainTouches {", 1)
        self.assertIn("_pendingTouches.push(packet)", queued)
        self.assertIn("!_touchDeliveryScheduled", queued)
        self.assertIn("dispatch_async(_writerQueue, ^{ [self drainTouches]; })", queued)
        self.assertNotRegex(queued, r"\b(?:IKernelPanelWriteTouch|IKernelPanelWait|_writeLock|send)\b")
        self.assertIn("IKernelPanelWriteTouch(fd, packet)", writer)
        self.assertIn("packets[capacity]", panel)
        self.assertIn("F_SETFL, fileStatus | O_NONBLOCK", panel)
        self.assertIn("IKernelPanelWait(fd, POLLOUT, 1000)", panel)
        self.assertIn("IKernelPanelWait(fd, POLLIN, -1)", panel)
        close = panel.split("- (void)closeOwnedSocket:(int)fd error:(NSError *)error {", 1)[1]
        self.assertLess(close.index("shutdown(fd, SHUT_RDWR)"), close.index("[_writeLock lock]"))

    def test_image_disk_readiness_uses_hostlink_frames_not_gpu_statistics(self) -> None:
        ready = ADAPTER.split("- (BOOL)isReady {", 1)[1].split(
            "- (BOOL)isRunning", 1
        )[0]
        self.assertIn("_bootShape == ONFKernariumLinuxBootShapeImageDisk", ready)
        self.assertIn(
            "_panelConnected.load() && _panelFrameReceived.load()",
            ready,
        )
        panel = ADAPTER.split("panel.frameReceived =", 1)[1].split(
            "panel.connectionChanged =", 1
        )[0]
        self.assertIn("strongSelf->_panelFrameReceived.store(true);", panel)
        self.assertIn("strongSelf->_ready = YES;", panel)
        disconnected = ADAPTER.split("if (!connected)", 1)[1].split(
            "if (panelError)", 1
        )[0]
        self.assertIn("strongSelf->_ready = NO;", disconnected)
        self.assertIn("[strongSelf cancelAllTouches];", disconnected)
        tick = ADAPTER.split("- (void)scheduleControlTick", 1)[1]
        image_branch = tick.index(
            "if (self->_bootShape == ONFKernariumLinuxBootShapeImageDisk)"
        )
        gpu_branch = tick.index("if (executing && !self->_stopRequested)")
        self.assertLess(image_branch, gpu_branch)
        image_tick = tick[image_branch:gpu_branch]
        self.assertIn("self->_panelConnected.load()", image_tick)
        self.assertIn("self->_panelFrameReceived.load()", image_tick)
        self.assertNotIn("presented_frames", image_tick)

    def test_panel_reconnect_waits_for_main_queue_disconnect_cleanup(self) -> None:
        connector = ADAPTER.split("- (void)connectPanelLoop {", 1)[1].split(
            "- (void)provisioningLoop {", 1
        )[0]
        before_connect = connector.split(
            "kernarium_runtime_loader_connect_vsock(27042, 250)", 1
        )[0]
        self.assertIn("if (existing) {", before_connect)
        self.assertNotIn("_panelBridge = nil", before_connect)
        self.assertNotIn("[existing stop]", before_connect)
        callback = connector.split("panel.connectionChanged =", 1)[1].split(
            "UIView *view = panel.displayView", 1
        )[0]
        self.assertIn("strongSelf->_panelBridge == endedPanel", callback)
        self.assertIn("strongSelf->_panelFrameReceived.store(false);", callback)
        self.assertIn("[strongSelf cancelAllTouches];", callback)
        frame = connector.split("panel.frameReceived =", 1)[1].split(
            "panel.connectionChanged =", 1
        )[0]
        self.assertIn("strongSelf->_panelBridge == activePanel", frame)
        finish = ADAPTER.split("- (void)finish:(NSError *)error {", 1)[1].split(
            "if (ActiveKernariumLinuxRuntime == self)", 1
        )[0]
        self.assertIn("_panelFrameReceived.store(false);", finish)

    def test_guest_console_has_a_dedicated_visible_runtime_log(self) -> None:
        for source in (ADAPTER, DIAGNOSTICS, RUNTIME_LOG):
            self.assertIn("Firmware-linux-console.log", source)
        self.assertIn("OpenLinuxConsoleLog();", ADAPTER)
        self.assertIn("AppendLinuxConsoleLog(bytes, length);", ADAPTER)
        self.assertIn("capture=attached; kernel and guest output follows", ADAPTER)
        self.assertIn("===== 本轮 Linux 客体控制台 =====", RUNTIME_LOG)
        self.assertIn("尚未收到本轮 Linux 客体输出", RUNTIME_LOG)
        self.assertIn("Firmware-linux-console-previous.log", DIAGNOSTICS)
        self.assertIn("Firmware-linux-console-previous.log", RUNTIME_LOG)
        self.assertIn("regularExpressionWithPattern", RUNTIME_LOG)
        self.assertIn("self.reading = YES;", RUNTIME_LOG)
        self.assertIn('dispatch_queue_create("org.oldnewios.runtime-log-reader", DISPATCH_QUEUE_SERIAL)', RUNTIME_LOG)
        self.assertIn("dispatch_async(self.readQueue, ^{", RUNTIME_LOG)
        self.assertIn("===== 上一轮 Linux 客体控制台 =====", RUNTIME_LOG)
        self.assertNotIn("NSString *hostText = RuntimeLogText(hostURL, &hostSize);", RUNTIME_LOG)
        self.assertIn("const BOOL changed = !hasRead ||", RUNTIME_LOG)
        self.assertIn("changed ? RuntimeLogText(linuxURL, nextLinuxSize) : nil", RUNTIME_LOG)
        self.assertIn("const NSUInteger limit = 32 * 1024;", RUNTIME_LOG)
        self.assertLess(RUNTIME_LOG.index("NSMutableString *combined"),
                        RUNTIME_LOG.index("dispatch_async(dispatch_get_main_queue()"))
        self.assertGreater(
            RUNTIME_LOG.index("===== 本轮 Linux 客体控制台 ====="),
            RUNTIME_LOG.index("===== 上一轮 Linux 客体控制台 ====="),
        )
        self.assertIn('"Firmware-last-runtime-stop.txt"', RUNTIME_LOG)

    def test_mesa_shader_cache_uses_writable_ios_caches_before_guest_load(self) -> None:
        self.assertIn("ConfigureLinuxMesaShaderCache();", ADAPTER)
        cache = ADAPTER.split("static void ConfigureLinuxMesaShaderCache(void)", 1)[1]
        cache = cache.split("NSError *LinuxRuntimeError", 1)[0]
        for token in (
            'getenv("MESA_SHADER_CACHE_DISABLE")',
            'NSSearchPathForDirectoriesInDomains(NSCachesDirectory',
            'createDirectoryAtPath:path',
            'setenv("MESA_SHADER_CACHE_DIR", path.fileSystemRepresentation, 0)',
            'setenv("MESA_SHADER_CACHE_MAX_SIZE", "64M", 0)',
            'setenv("MESA_SHADER_CACHE_DISABLE", "true", 0)',
        ):
            self.assertIn(token, cache)
        self.assertLess(ADAPTER.index("ConfigureLinuxMesaShaderCache();"),
                        ADAPTER.index("kernarium_runtime_loader_select("))

    def test_panel_frame_ready_requires_an_installed_image(self) -> None:
        panel = (ROOT / "firmware/ios/IKernelPanelBridge.mm").read_text(encoding="utf-8")
        self.assertIn("- (BOOL)presentRGBA:", panel)
        self.assertIn("NSMutableData *_frameBuffers[4]", panel)
        self.assertIn("frameBufferWithLength:(NSUInteger)length", panel)
        self.assertIn("recycleFrameBuffer:(NSData *)pixels", panel)
        self.assertIn("NSData *previousFrame = _presentedFrame;", panel)
        self.assertIn("[CATransaction setCompletionBlock:^{", panel)
        self.assertIn("[weakSelf.bridge recycleFrameBuffer:previousFrame];", panel)
        self.assertIn("self.layer.actions = @{@\"contents\": NSNull.null}", panel)
        frame = panel.split("- (void)queueFrame:", 1)[1].split("- (BOOL)sendTouchSlot:", 1)[0]
        self.assertIn("BOOL live = self->_connected && !self->_stopRequested;", frame)
        self.assertIn(
            "if (![self->_displayView presentRGBA:frame width:frameWidth height:frameHeight])",
            frame,
        )
        self.assertIn("if (self.frameReceived)", frame)
        self.assertNotIn(
            "presentRGBA:frame width:frameWidth height:frameHeight];\n        if (self.frameReceived)",
            frame,
        )

    def test_console_tap_does_not_mirror_kernarium_stdout(self) -> None:
        tap = ADAPTER.split("kernarium_runtime_loader_set_bounded_console_output_handler(", 1)[1]
        tap = tap.split("}, nil);", 1)[0]
        self.assertIn("AppendLinuxConsoleLog(bytes, length);", tap)
        self.assertNotRegex(tap, r"\b(?:stdout|stderr|STDOUT_FILENO|STDERR_FILENO)\b")
        self.assertIn('freopen(current.path.fileSystemRepresentation, "a", stdout);', DIAGNOSTICS)

    def test_runtime_start_and_failures_are_persisted_before_guest_output(self) -> None:
        for token in (
            'static void LinuxRuntimeLog(const char *format, ...)',
            'fputs("[KERNARIUM-LINUX] ", stderr);',
            'LinuxRuntimeLog("display accepted shape=%u',
            'LinuxRuntimeLog("worker entry shape=%u',
            'LinuxRuntimeLog("loader select=%d", selected);',
            'LinuxRuntimeLog("memory entitlements increased-limit=%u',
            'LinuxRuntimeLog("memory plan requested=%u',
            'LinuxRuntimeLog("gpu budget plan status=%d launch=%u/%u/%u MiB',
            "const int gpuPlanStatus = kernarium_runtime_loader_plan_gpu_budget(",
            "LinuxMemorySnapshot = snapshot;",
            "snapshot.gpu_plan_available_bytes = plan.available_bytes;",
            "snapshot.gpu_plan_guest_bytes = plan.guest_memory_bytes;",
            "snapshot.gpu_plan_engine_bytes = plan.engine_bytes;",
            "snapshot.gpu_plan_application_bytes = plan.application_bytes;",
            "snapshot.gpu_plan_headroom_bytes = plan.headroom_bytes;",
            "stats.gpu_memory_budget_bytes",
            "stats.gpu_memory_used_bytes",
            'LinuxRuntimeLog("boot request shape=image-disk',
            'LinuxRuntimeLog("loader run enter display=%.0fx%.0f dpi=%u"',
            'LinuxRuntimeLog("loader run returned status=%d", status);',
            'LinuxRuntimeLog("finish previous-state=%ld error-code=%ld message=%s"',
        ):
            self.assertIn(token, ADAPTER)
        self.assertNotIn('NSLog(@"Kernarium Linux memory entitlements', ADAPTER)
        self.assertNotIn('NSLog(@"Kernarium Linux memory plan', ADAPTER)
        self.assertNotIn('NSLog(@"Kernarium Linux GPU budget', ADAPTER)

    def test_invalid_prepared_cache_resumes_original_upload_connection(self) -> None:
        self.assertIn(
            "ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs",
            HEADER,
        )
        self.assertIn("dispatch_sync(dispatch_get_main_queue(), ^{", ADAPTER)
        no_inputs = ADAPTER.split("if (appleInputs.count != 3)", 1)[1].split(
            "[self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseVerifying",
            1,
        )[0]
        forget = no_inputs.index("ForgetPreparedDataDisk(_dataDisk);")
        request = no_inputs.index(
            "ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs"
        )
        close = no_inputs.index("close(descriptor);", request)
        self.assertLess(forget, request)
        self.assertLess(request, close)
        self.assertIn("kernariumLinuxCacheRepairInputsRequired:", HEADER)
        self.assertIn("completionClaim->compare_exchange_strong", ADAPTER)
        self.assertIn("!replyReceived || repairError || repairInputs.count != 3", ADAPTER)
        validation = ADAPTER.split("NSMutableArray<NSDictionary *> *files", 1)[1].split(
            "[self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseWaitingForGuest",
            1,
        )[0]
        self.assertIn("close(descriptor);", validation)
        self.assertIn("self.linuxCacheRepairInputsCompletion = [completion copy];", MAIN)
        self.assertIn("ONFKernariumLinuxFindVerifiedAppleInputs(", MAIN)
        self.assertIn("beginComponentDownload:downloadRecord", MAIN)
        self.assertIn("verifyLinuxCacheRepairInputsAllowingDownload:NO", MAIN)
        self.assertIn('manager.record[@"state"] isEqual:@"paused"', MAIN)
        self.assertIn('manager.record[@"state"] isEqual:@"extracted"', MAIN)
        self.assertIn("IPSWGenerationManager.shared.busy", MAIN)
        self.assertIn("scheduleLinuxCacheRepairRetryAfter:", MAIN)
        self.assertIn("strongSelf.linuxCacheRepairInputsGeneration != generation", MAIN)
        retry = MAIN.split("- (void)scheduleLinuxCacheRepairRetryAfter:", 1)[1].split(
            "- (void)verifyLinuxCacheRepairInputsAllowingDownload:", 1
        )[0]
        self.assertIn("UIApplicationStateActive", retry)
        self.assertIn("[manager beginComponentDownload:record];", retry)
        self.assertIn("系统正在关机，缓存恢复已取消", MAIN)
        shutdown = MAIN.split("- (void)shutdown {", 1)[1].split("- (void)home {", 1)[0]
        self.assertLess(
            shutdown.index("self.shuttingDown = YES"),
            shutdown.index("finishLinuxCacheRepairInputs:nil"),
        )
        foreground = MAIN.split("- (void)foreground {", 1)[1].split(
            "- (void)frame", 1
        )[0]
        self.assertIn("scheduleLinuxCacheRepairRetryAfter:0.0", foreground)
        stopped = MAIN.split("- (void)engineStopped:", 1)[1].split(
            "- (void)memoryWarning:", 1
        )[0]
        self.assertIn("Firmware-last-runtime-stop.txt", stopped)
        self.assertIn("HOST-RUNTIME-STOP-FINALIZED", stopped)
        self.assertIn("BOOL markerCleared = receiptSaved &&", stopped)
        self.assertIn("BOOL stopFinalized = receiptSaved && markerCleared;", stopped)
        self.assertIn("receipt[ONFIDroidmonyRawExitStatusKey]", stopped)
        self.assertIn("receipt[ONFIDroidmonyGuestStopReasonKey]", stopped)
        self.assertIn("removeItemAtURL:LaunchMarker()", stopped)
        self.assertNotIn("linuxRepairFolder", stopped)
        self.assertNotIn("[self start:linuxRepairFolder];", stopped)
        self.assertNotIn("linuxCacheRepairRestartPending", MAIN)

    def test_gpu_budget_shortfall_warns_but_keeps_upstream_launch_behavior(self) -> None:
        start = ADAPTER.index("snapshot.gpu_plan_short_of_floor")
        section = ADAPTER[start:ADAPTER.index("if (_skipRun.load()) return nil;", start)]
        log = section.index('LinuxRuntimeLog("gpu budget plan status=%d')
        fatal = section.index("if (gpuPlanStatus != 0)")
        warning = section.index("if (plan.short_of_floor)")
        self.assertLess(log, fatal)
        self.assertLess(fatal, warning)
        self.assertNotIn("gpuPlanStatus != 0 || plan.short_of_floor", section)
        self.assertIn("continuing because Kernarium/iDroid upstream does", section)
        self.assertIn("启动计划低于 352 MiB 安全底线", MAIN)
        live = MAIN.split("if (hasSnapshot && snapshot.live_statistics_available)", 1)[1].split(
            "} else if (hasSnapshot && snapshot.gpu_plan_bytes)", 1
        )[0]
        self.assertIn("gpuShortfall", live)

    def test_product_factory_does_not_claim_launchd_or_desktop_boot(self) -> None:
        self.assertNotIn("ForValidation", HEADER)
        self.assertNotIn("ForValidation", ADAPTER)
        self.assertIn("ONFMakeKernariumLinuxRuntime", ADAPTER)
        self.assertNotIn("launchd", ADAPTER)
        self.assertNotIn("SpringBoard", ADAPTER)

    def test_userspace_route_explicitly_skips_apple_and_guest_verification(self) -> None:
        guest = LOCK["ios_userspace"]["guest"]
        self.assertIs(guest["guest_signature_verification"], False)
        self.assertIs(guest["apple_boot_authorization_required"], False)
        self.assertEqual(guest["signature_policy"], "skipped-idroid-parity")
        self.assertIn(
            "static BOOL ONFModernLaunchAdmissionClosed(NSDictionary *manifest)\n"
            "{\n"
            "    if ([manifest[@\"format\"] isEqual:@4]) return NO;\n",
            MODERN,
        )
        self.assertIn(
            'if ([manifest[@"format"] isEqual:@4]) return ONFModernRouteKernariumLinux;',
            MODERN,
        )
        self.assertIn("case ONFModernRouteKernariumLinux:", MODERN)
        self.assertIn("· 已跳过固件验签 · 启动待验证", MAIN)

    def test_package_sets_skipped_policy_without_claiming_verification(self) -> None:
        self.assertIn(
            'ONFKernariumLinuxSignaturePolicy = @"skipped-idroid-parity"',
            PACKAGE,
        )
        self.assertIn('resolved[@"_onfLinuxGuestSignatureVerification"] = @NO;', PACKAGE)
        self.assertIn('resolved[@"_onfLinuxAppleBootAuthorizationRequired"] = @NO;', PACKAGE)
        self.assertIn('resolved[@"_onfLinuxSignaturePolicy"] = ONFKernariumLinuxSignaturePolicy;', PACKAGE)
        self.assertNotIn('manifest[@"guestSignatureVerification"]', PACKAGE)
        self.assertNotIn('manifest[@"appleBootAuthorizationRequired"]', PACKAGE)
        for verifier in (
            "SecStaticCodeCheckValidity",
            "SecTrustEvaluate",
            "SecCodeCopy",
            "appleSignatureVerification",
            "secureBoot",
            "apImg4Ticket",
            "StaticTrustCache",
            "Cryptex1,SystemTrustCache",
        ):
            self.assertNotIn(verifier, PACKAGE)

    def test_external_package_contract_accepts_builder_overlay_plan(self) -> None:
        for token in (
            "BOOL externalPackage = NO;",
            "BOOL overlayIncluded = NO;",
            'manifest[@"externalPackage"]',
            'manifest[@"overlayIncluded"]',
            "const long long minimumOverlayGiB = compact ? ONFKernariumLinuxCompactOverlayGiB : 1;",
            'artifacts[@"overlayBytes"]',
            'manifest[@"rootfsSHA256"]',
            'artifacts[@"linuxRootfsSha256"]',
            'artifacts[@"overlayIncluded"]',
            'manifest[@"hostlink"]',
            'ONFKernariumLinuxResolvePath(folder, manifest[@"overlay"], NO, &problem)',
        ):
            self.assertIn(token, PACKAGE)
        self.assertNotIn("48, 256", PACKAGE)
        self.assertNotIn("至少 48 GiB", PACKAGE)

    def test_compact_package_contract_uses_erofs_api65_and_sparse_data_disk(self) -> None:
        for token in (
            'ONFKernariumLinuxCompactPackageMode = @"compact-image-boot"',
            "ONFKernariumLinuxCompactMinimumRootfsBytes = 32ULL << 20",
            "ONFKernariumLinuxCompactMaximumRootfsBytes = 128ULL << 20",
            "ONFKernariumLinuxCompactRootfsAlignment = 16ULL << 20",
            "ONFKernariumLinuxCompactOverlayGiB = 48",
            "ONFKernariumLinuxCompactDataLayout = 2",
            "ONFKernariumLinuxImageBootAPIVersion = 65",
            '[manifest[@"linuxRootfs"] isEqual:@"linux-rootfs.erofs"]',
            '[manifest[@"rootfsFormat"] isEqual:@"erofs"]',
            "[rootfs.pathExtension.lowercaseString isEqual:@\"erofs\"]",
            "ONFKernariumLinuxIsEROFS(rootfs, &problem)",
            '[manifest[@"dataDisk"] isEqual:@"linux-data.img"]',
            '[manifest[@"imageInit"] isEqual:@"/sbin/init"]',
            '!manifest[@"overlay"] && !manifest[@"overlaySHA256"]',
            '!artifacts[@"overlaySha256"]',
            'artifacts[@"dataDiskBytes"]',
            'artifacts[@"imageBootApiVersion"]',
            '[manifest[@"ikernelArtifact"] isEqual:@"ikernel"]',
            'artifacts[@"compactDataSeedBytes"]',
            'artifacts[@"compactDataSeedSha256"]',
            'resolved[@"_onfLinuxImageBoot"] = @(compact);',
            'resolved[@"_onfLinuxDataDiskURL"] = dataDisk;',
            'resolved[@"_onfLinuxDataLayout"] = manifest[@"dataLayout"];',
        ):
            self.assertIn(token, PACKAGE)

        full = PACKAGE.split(
            "static NSDictionary *ONFKernariumLinuxVerifyPackage(", 1
        )[1]
        image_branch = full.split("if (imageBoot) {", 1)[1].split("} else {", 1)[0]
        legacy_branch = full.split("} else {", 1)[1]
        self.assertIn("ONFKernariumLinuxSameFile(rootfs, dataDisk)", image_branch)
        self.assertNotIn("ONFKernariumLinuxEnsureOverlay", image_branch)
        self.assertNotIn("ONFKernariumLinuxCreateSparseOverlay", image_branch)
        self.assertIn("ONFKernariumLinuxEnsureOverlay", legacy_branch)

    def test_compact_runtime_requests_image_and_data_disk_not_legacy_overlay(self) -> None:
        for token in (
            "configuration.imageURL = manifest[@\"_onfLinuxRootfsURL\"];",
            "configuration.imageInitPath = manifest[@\"_onfLinuxImageInit\"];",
            "configuration.dataDiskURL = manifest[@\"_onfLinuxDataDiskURL\"];",
            "configuration.dataDiskGiB = [manifest[@\"_onfLinuxDataDiskGiB\"] unsignedIntValue];",
            "configuration.dataLayout = [manifest[@\"_onfLinuxDataLayout\"] unsignedIntValue];",
            "configuration.appleInputs = usingPreparedLinuxDataDisk",
            "request.image_path = imagePath;",
            "request.image_init = _imageInit ? initPath : nullptr;",
            "request.data_disk_path = dataDiskPath;",
            "request.data_gib = _dataGiB;",
            "request.data_layout = _dataLayout;",
        ):
            self.assertIn(token, MAIN if token.startswith("configuration.") else ADAPTER)
        branch = ADAPTER.split(
            "if (_bootShape == ONFKernariumLinuxBootShapeImageDisk) {", 1
        )[1].split("} else {", 1)[0]
        self.assertNotIn("request.rootfs_path", branch)
        self.assertNotIn("request.overlay_path", branch)
        self.assertIn("request.rootfs_path = rootfsPath", ADAPTER)
        self.assertIn("request.overlay_path = overlayPath", ADAPTER)

    def test_listing_validation_is_metadata_only_and_full_sha_is_separate(self) -> None:
        metadata = PACKAGE.split(
            "static NSDictionary *ONFKernariumLinuxValidatePackage(", 1
        )[1].split("static NSDictionary *ONFKernariumLinuxVerifyPackage(", 1)[0]
        full = PACKAGE.split(
            "static NSDictionary *ONFKernariumLinuxVerifyPackage(", 1
        )[1]
        validate = MAIN.split("static NSDictionary *Validate(", 1)[1].split(
            "#if defined(ONF_ENABLE_KERNARIUM_LINUX)\nstatic atomic_bool ONFBundled", 1
        )[0]
        self.assertIn(
            "ONFKernariumLinuxValidatePackage(root, manifest, error)",
            validate,
        )
        self.assertNotIn("ONFKernariumLinuxVerifyPackage", validate)
        self.assertNotIn("ONFKernariumLinuxFileSHA256(", metadata)
        self.assertIn("ONFKernariumLinuxVerifyPackage", MAIN)
        self.assertIn("ONFKernariumLinuxFileSHA256(rootfs, error)", full)
        self.assertIn('verified[@"_onfLinuxPayloadVerified"] = @YES;', full)
        self.assertIn('resolved[@"_onfLinuxPayloadVerified"] = @NO;', metadata)

    def test_import_and_start_hash_rootfs_on_background_before_moving_or_starting(self) -> None:
        importer = MAIN.split(
            "- (void)documentPicker:(UIDocumentPickerViewController *)controller "
            "didPickDocumentsAtURLs:", 1
        )[1].split("- (BOOL)guestReady", 1)[0]
        starter = MAIN.split("- (void)start:(NSURL *)folder {", 1)[1].split(
            "- (void)frame {", 1
        )[0]
        for source in (importer, starter):
            self.assertIn("dispatch_get_global_queue(QOS_CLASS_UTILITY, 0)", source)
            self.assertIn("ONFKernariumLinuxVerifyPackage(", source)
        self.assertIn("ONFKernariumLinuxVerifyPackage(stagedManifest, &error)", importer)
        self.assertIn("moveItemAtURL:staging toURL:destination", importer)
        self.assertIn("ONFKernariumLinuxVerifyPackage(manifest, &verifyError)", starter)
        self.assertIn("strongSelf.verifiedLinuxManifest = verifiedManifest;", starter)
        self.assertIn("[strongSelf start:folder];", starter)
        self.assertIn("self.linuxVerificationFolder = folder;", starter)
        self.assertIn("@\"正在校验外置 Linux rootfs 完整性", starter)
        self.assertIn("strongSelf.verifiedLinuxManifestFolder = folder;", starter)
        self.assertIn("[self.verifiedLinuxManifestFolder isEqual:folder]", starter)

    def test_sparse_overlay_is_created_atomically_by_the_app(self) -> None:
        for token in (
            "ONFKernariumLinuxCreateSparseOverlay(NSURL *overlay",
            "O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC",
            "fchmod(descriptor, 0644)",
            "ftruncate(descriptor, (off_t)expectedBytes)",
            "fsync(descriptor)",
            "fstat(descriptor, &created)",
            "created.st_blocks * 512ULL >= expectedBytes",
            "rename(temporary.fileSystemRepresentation, overlay.fileSystemRepresentation)",
            "return ONFKernariumLinuxCreateSparseOverlay(overlay, expectedBytes, error);",
            "ONFKernariumLinuxEnsureReadOnlyRootfs",
            "& ~((mode_t)0222)",
        ):
            self.assertIn(token, PACKAGE)
        self.assertNotIn("contentsEqualAtPath", PACKAGE)

    def test_home_defaults_to_compact_linux_and_keeps_external_import_optional(self) -> None:
        for token in (
            'FirmwareCard(@"底层 Linux 空间占用"',
            "内置 EROFS 32–128 MiB · Apple 三件 8.25 GB · 首次准备占用数十 GiB（实际首次准备峰值待真机测量） · 48 GiB 数据盘按需稀疏增长",
            "内置 EROFS 引导层 · Apple 三件 8.25 GB · 已跳过固件验签 · 启动待验证",
            "可选外置诊断包 · 已跳过固件验签 · 启动待验证",
            'FirmwareCard(@"导入底层 Linux（可选）"',
            "正常启动无需导入 · 仅外置回退/诊断时使用；支持紧凑 EROFS 或完整 prepared 包（约 28 GB+）",
            "^{ [weakSelf importLinuxFolder]; }",
            "- (void)importLinuxFolder",
            "BOOL requireLinux = self.linuxPicker;",
            "所选文件夹不是底层 Linux 包（format 4）",
        ):
            self.assertIn(token, MAIN)
        self.assertNotIn("外置 rootfs · 完整 prepared", MAIN)
        self.assertNotIn("Kernarium Linux + ikernel · 外置 userspace", MAIN)
        self.assertLess(
            MAIN.index('FirmwareCard(@"底层 Linux 空间占用"'),
            MAIN.index('FirmwareCard(@"导入底层 Linux（可选）"'),
        )

    def test_compact_size_copy_does_not_claim_an_unmeasured_exact_peak(self) -> None:
        self.assertNotIn("15 GiB", MAIN)
        self.assertNotIn("15 GiB", ADAPTER)
        self.assertIn(
            "首次准备占用数十 GiB（实际首次准备峰值待真机测量）", MAIN
        )
        self.assertIn(
            "首次准备占用数十 GiB，实际首次准备峰值待真机测量", ADAPTER
        )

    def test_prepared_data_disk_repeat_boot_skips_apple_reverification(self) -> None:
        for token in (
            "ONFKernariumLinuxDataDiskIsPrepared",
            "ONFKernariumLinuxDataDiskMarkPrepared",
            'FOUNDATION_EXPORT BOOL\nONFKernariumLinuxDataDiskIsPrepared(',
            'FOUNDATION_EXPORT BOOL\nONFKernariumLinuxDataDiskMarkPrepared(',
        ):
            self.assertIn(token, HEADER)
        for token in (
            "static NSString *PreparedDataDiskGUID(NSURL *dataDiskURL)",
            "const ssize_t count = pread(descriptor, raw, sizeof(raw), 512 + 56);",
            "ONFKernariumLinuxDataDiskIsPrepared(\n    NSURL *dataDiskURL, uint32_t dataGiB)",
            "ONFKernariumLinuxDataDiskMarkPrepared(\n    NSURL *dataDiskURL, uint32_t dataGiB)",
            "Kernarium-Linux-Prepared.plist",
            "ForgetPreparedDataDisk(_dataDisk);",
            "ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs",
        ):
            self.assertIn(token, ADAPTER)
        skip = MAIN.split(
            "if ([manifest[@\"_onfLinuxImageBoot\"] isEqual:@YES] &&", 1
        )[1].split(
            "#else", 1
        )[0]
        self.assertIn(
            "ONFKernariumLinuxDataDiskIsPrepared(\n"
            "                    manifest[@\"_onfLinuxDataDiskURL\"],\n"
            "                    [manifest[@\"_onfLinuxDataDiskGiB\"] unsignedIntValue])",
            skip,
        )
        self.assertIn("跳过 8.25 GB Apple 输入复核", skip)
        self.assertIn("usingPreparedLinuxDataDisk = YES;", skip)
        self.assertIn(
            "configuration.appleInputs = usingPreparedLinuxDataDisk\n"
            "                ? @[] : self.verifiedLinuxAppleInputs;",
            MAIN,
        )
        self.assertIn("self.verifiedLinuxAppleInputs = nil;", MAIN)
        factory = ADAPTER.split(
            "ONFMakeKernariumLinuxRuntime(\n"
            "    ONFKernariumLinuxRuntimeConfiguration configuration",
            1
        )[1]
        self.assertIn(
            "ONFKernariumLinuxDataDiskIsPrepared(dataDisk, configuration.dataDiskGiB)",
            factory,
        )
        self.assertIn(
            "仅已准备数据盘可直接启动",
            factory,
        )

    def test_raw_ext4_prepared_receipt_key_preserves_gpt_and_rejects_other_layouts(self) -> None:
        receipt = ADAPTER.split(
            "static NSString *PreparedDataDiskEncodedKey", 1
        )[1].split("static NSString *PreparedDataDiskReceiptPath", 1)[0]
        for token in (
            "static NSString *PreparedDataDiskReceiptKey(NSURL *dataDiskURL, uint32_t dataGiB)",
            "if (fstat(descriptor, &attributes) != 0 ||",
            'memcmp(gptSignature, "EFI PART", sizeof(gptSignature)) == 0',
            "if (gpt) {",
            "superblock[56] == 0x53 && superblock[57] == 0xef",
            'memcmp(superblock + 120, "kernarium-data", 14) == 0',
            "superblock[134] == 0 && superblock[135] == 0",
            "arc4random_buf(raw, sizeof(raw));",
            "pwrite(descriptor, raw, sizeof(raw), 512 + 56)",
            "fsync(descriptor) == 0",
            "if (!kernariumExt4)",
        ):
            self.assertIn(token, receipt)
        self.assertNotIn("PreparedDataDiskGUID(dataDiskURL)", receipt)

        metadata_check = receipt.index("if (fstat(descriptor, &attributes) != 0 ||")
        gpt_check = receipt.index("const BOOL gpt =")
        gpt_branch = receipt.index("if (gpt) {")
        ext4_check = receipt.index("const BOOL kernariumExt4 =")
        ext4_reject = receipt.index("if (!kernariumExt4)")
        raw_key_read = receipt.index(
            "if (pread(descriptor, raw, sizeof(raw), 512 + 56) == (ssize_t)sizeof(raw)) {",
            ext4_reject,
        )
        random_key = receipt.index("arc4random_buf(raw, sizeof(raw));")
        self.assertLess(metadata_check, gpt_check)
        self.assertLess(gpt_check, gpt_branch)
        self.assertLess(gpt_branch, ext4_check)
        self.assertLess(ext4_check, ext4_reject)
        self.assertLess(ext4_reject, raw_key_read)
        self.assertLess(raw_key_read, random_key)

        gpt_only = receipt[gpt_branch:ext4_check]
        self.assertIn(
            "const ssize_t count = pread(descriptor, raw, sizeof(raw), 512 + 56);",
            gpt_only,
        )
        self.assertIn("return existing;", gpt_only)
        self.assertNotIn("arc4random_buf", gpt_only)
        self.assertNotIn("pwrite", gpt_only)

        ext4_only = receipt[ext4_check:raw_key_read]
        self.assertIn("if (!kernariumExt4)", ext4_only)
        self.assertIn("return nil;", ext4_only)

        other_layout = receipt[metadata_check:gpt_check]
        self.assertIn("attributes.st_size != (off_t)expectedBytes", other_layout)
        self.assertIn("return nil;", other_layout)

        self.assertIn("raw kernarium-data ext4", HEADER)
        mark = ADAPTER.split(
            "extern \"C\" BOOL ONFKernariumLinuxDataDiskMarkPrepared(", 1
        )[1].split("extern \"C\" id<ONFGuestRuntimeBackend>", 1)[0]
        self.assertIn(
            "PreparedDataDiskReceiptKey(dataDiskURL, dataGiB)",
            mark,
        )
        is_prepared = ADAPTER.split(
            "extern \"C\" BOOL ONFKernariumLinuxDataDiskIsPrepared(", 1
        )[1].split("extern \"C\" BOOL ONFKernariumLinuxDataDiskMarkPrepared(", 1)[0]
        self.assertIn("PreparedDataDiskGUID(dataDiskURL)", is_prepared)
        self.assertNotIn("PreparedDataDiskReceiptKey", is_prepared)

    def test_settings_page_exposes_memory_gpu_jit_and_optional_linux_import(self) -> None:
        settings = MAIN.split("- (void)showSettings:(UIBarButtonItem *)sender {", 1)[1].split(
            "- (void)sourcesChanged:", 1
        )[0]
        for token in (
            "ONFKernariumSettingsController",
            "initWithGuestMemoryMiB:self.linuxGuestMemoryMiB",
            "importEnabled:!self.started",
            "dispatch_async(dispatch_get_main_queue(), ^{ [weakSelf importLinuxFolder]; });",
            "settings.liveStatusProvider = ^NSDictionary<NSString *, NSString *> *{",
            "pushViewController:settings animated:YES",
        ):
            self.assertIn(token, settings)
        for token in (
            'self.title = @"设置"',
            "titleForHeaderInSection",
            'title": @"Linux / iDroid 客体 RAM 请求"',
            'title": @"内存 entitlement / EVA"',
            'title": @"GPU 共享内存"',
            'title": @"JIT"',
            'title": @"导入底层 Linux（可选）"',
            "ONFKernariumLinuxReadMemorySnapshot(&snapshot)",
            "snapshot.gpu_memory_used_bytes",
            "snapshot.gpu_memory_budget_bytes",
            "snapshot.extended_virtual_addressing",
            "EVA 扩大可映射地址空间，不增加物理 RAM。",
            "不是单独的固定 VRAM",
            "self.liveStatusProvider ? self.liveStatusProvider() : nil",
            'liveStatus[@"jit"]',
            "self.started && !self.engineEnded && !self.poweredOff",
            "[self.guestBackend isExecutionPrepared]",
            "[self.guestBackend isRunning]",
            "[self.guestBackend hasReceivedDisplayFrame]",
            "ONFIDroidmonyExecutionDetail(",
            "guestMemory", "guestHeld", "memoryAuthorization",
            "@selector(hostVulkanStatus)",
            "当前 iDroidmony 会话没有 Kernarium entitlement/EVA 采样",
            "ONFHostBatteryPercent(device.batteryLevel)",
            "（不代表客体电量）",
        ):
            self.assertIn(token, MAIN)

        status_provider = MAIN.split(
            "- (NSDictionary<NSString *, NSString *> *)currentRuntimeSettingsStatus {", 1
        )[1].split("- (void)showSettings:", 1)[0]
        self.assertIn('status[@"guestHeld"] =', status_provider)
        self.assertIn('status[@"memoryAuthorization"] =', status_provider)
        self.assertIn('status[@"gpu"] =', status_provider)
        self.assertIn('return status.copy;', status_provider)
        self.assertIn('initWithImage:[UIImage systemImageNamed:@"gearshape"]', MAIN)
        self.assertIn("target:self action:@selector(showSettings:)]", MAIN)
        self.assertIn('self.settingsButton.accessibilityLabel = @"设置";', MAIN)
        self.assertIn("self.navigationItem.rightBarButtonItems = @[self.shutdownButton,self.pauseButton,self.logButton,self.settingsButton];", MAIN)

    def test_bundled_compact_package_auto_registers_off_main_and_preserves_data(self) -> None:
        registration = MAIN.split(
            "static atomic_bool ONFBundledKernariumLinuxRegistrationRunning = false;", 1
        )[1].split('#import "ArchiveImport.inc"', 1)[0]
        for token in (
            "NSBundle.mainBundle",
            '[bundle.resourceURL URLByAppendingPathComponent:@"KernariumLinux" isDirectory:YES]',
            '[sourceManifest[@"packageMode"] isEqual:@"compact-image-boot"]',
            '@"Kernarium-Linux-Bundled"',
            "copyItemAtURL:source toURL:staging",
            "ONFKernariumLinuxVerifyPackage(stagedManifest, &error)",
            'NSURL *originalData = [target URLByAppendingPathComponent:@"linux-data.img"]',
            "moveItemAtURL:originalData toURL:preservedData",
            "moveItemAtURL:preservedData toURL:installedData",
            "moveItemAtURL:preservedData toURL:originalData",
            "dispatch_get_global_queue(QOS_CLASS_UTILITY, 0)",
            "ONFBundledKernariumLinuxRegistrationRunning",
            'postNotificationName:@"FirmwareSourcesChanged"',
            "static BOOL ONFBundledKernariumLinuxRegistrationActive(void)",
            "static BOOL ONFIsBundledKernariumLinuxFolder(NSURL *folder)",
        ):
            self.assertIn(token, registration)
        self.assertIn("ScheduleBundledKernariumLinuxRegistration();", MAIN.split(
            "didFinishLaunchingWithOptions", 1
        )[1])
        self.assertLess(
            registration.index("RegisterBundledKernariumLinuxPackageImpl();"),
            registration.index("postNotificationName:@\"FirmwareSourcesChanged\""),
        )
        self.assertIn("ONFBundledKernariumLinuxRegistrationActive() &&\n"
                      "        ONFIsBundledKernariumLinuxFolder(folder)", MAIN)

    def test_exact_three_download_waits_only_on_its_matching_record_and_folder(self) -> None:
        callback = MAIN.split("- (void)inputsDownloadChanged:", 1)[1].split(
            "#if defined(ONF_ENABLE_KERNARIUM_LINUX)", 1
        )[0]
        for token in (
            "IPSWTaskManager *manager = IPSWTaskManager.shared;",
            "NSURL *expectedFolder = self.linuxPendingDownloadFolder;",
            "![expectedFolder isEqual:manager.folder]",
            "ONFKernariumLinuxCompactComponentPlan",
            "IPSWRecordedComponentError(manager.record)",
            "componentDownloadCanceled",
            "self.linuxPendingDownloadFolder = nil",
            "[self start:folder];",
        ):
            self.assertIn(token, callback)
        self.assertIn("linuxPendingDownloadFolder = downloadRecord[@\"folder\"]", MAIN)
        self.assertIn("linuxPendingDownloadFolder = IPSWTaskManager.shared.folder", MAIN)
        self.assertIn(
            "compact Apple 三件输入已校验并保存，正在继续启动底层 Linux。",
            TASKS,
        )

    def test_guest_provisioning_protocol_is_pinned_kfprov_and_kfpack(self) -> None:
        for token in (
            "constexpr uint32_t ProvisioningUploadPort = 27043;",
            "constexpr uint32_t ProvisioningVersion = 1;",
            "constexpr size_t ProvisioningHeaderSize = 96;",
            "constexpr size_t ProvisioningCompletionSize = 16;",
            "constexpr size_t ProvisioningDigestSize = 48;",
            '"DeviceTree.n841ap.im4p",\n        37026ULL,',
            '"094-32062-048.dmg.aea",\n        1677721600ULL,',
            '"094-31934-048.dmg.aea",\n        6576668672ULL,',
            "2822c463c4e98fb2f9a74b25faf699cfc9ad7299e50977e3f60301c16903e13a62f802e722ba54a3d5867ff975dd65e4",
            "f88a1e6d804e9436c8a1bb428b530bd89005db7795f3b2103fb8c80eb71f68ab6d6c27ba94985fa1e95c0ce3b1a71cbb",
            "29a745ad915645f616561d617d16b48116a8ba4fab38012a70633a577eac6a8522e4babe7b5bd4f1d1a31798eae9eb39",
            'memcpy(header, "KFPROV01", 8);',
            "PutLE32(header + 8, ProvisioningVersion);",
            "PutLE32(header + 12, (uint32_t)ProvisioningHeaderSize);",
            "PutLE32(header + 16, (uint32_t)index);",
            "PutLE32(header + 20, 0);",
            "PutLE32(header + 24, nameLength);",
            "PutLE32(header + 28, 0);",
            "PutLE64(header + 32, expected);",
            "memcpy(header + 40, transferDigest.bytes",
            "PutLE64(header + 88, 0);",
            "ReadExactWithCancellation(descriptor, completion, sizeof(completion)",
            'memcmp(completion, "KFPACK01", 8)',
            "GetLE32(completion + 8)",
            "GetLE32(completion + 12)",
            "case 7: return @\"客体写入固件临时文件或离线 FCS 密钥缓存失败\";",
            "case 13: return @\"客体 prepared 状态校验失败\";",
            "if (_panelConnected.load())",
            "ONFKernariumLinuxProvisioningPhaseAlreadyPrepared",
            "strongSelf->_panelConnected.store(false);",
        ):
            self.assertIn(token, ADAPTER)
        self.assertNotIn("@(pinned.component)", ADAPTER)
        self.assertNotIn("@(pinned.file)", ADAPTER)
        self.assertNotIn("@(pinned.manifestSHA384)", ADAPTER)
        self.assertIn("NSString *pinnedComponent = [NSString stringWithUTF8String:pinned.component];", ADAPTER)
        self.assertIn("NSString *pinnedFile = [NSString stringWithUTF8String:pinned.file];", ADAPTER)
        self.assertIn(
            "NSString *pinnedManifestDigest =\n"
            "                [NSString stringWithUTF8String:pinned.manifestSHA384];",
            ADAPTER,
        )
        for token in (
            '@"manifestSHA384": manifestDigestHex,',
            '@"transferSHA384": transferDigestHex,',
            '@"transferDigest":',
            "(pinned.aea",
            "[transferDigestHex isEqual:manifestDigestHex]",
            "![transferDigestHex isEqual:manifestDigestHex]",
        ):
            self.assertIn(token, ADAPTER)
        self.assertNotIn("memcpy(header + 40, manifestDigest.bytes", ADAPTER)
        positions = [
            ADAPTER.index('"DeviceTree.n841ap.im4p"'),
            ADAPTER.index('"094-32062-048.dmg.aea"'),
            ADAPTER.index('"094-31934-048.dmg.aea"'),
        ]
        self.assertEqual(positions, sorted(positions))
        loop = ADAPTER.split("- (void)provisioningLoop {", 1)[1].split(
            "- (void)scheduleControlTick", 1
        )[0]
        self.assertLess(
            loop.index("sent += received;"),
            loop.index("ReadExactWithCancellation(descriptor, completion"),
        )
        already_prepared = loop.split("if (_panelConnected.load())")[-1]
        already_prepared = already_prepared.split(
            "ONFKernariumLinuxProvisioningPhaseAlreadyPrepared", 1
        )[0]
        self.assertIn(
            "ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB)",
            already_prepared,
        )

    def test_bundled_package_supersedes_old_manual_compact_packages(self) -> None:
        for token in (
            "ONFIsSupersededCompactLinuxPackage",
            "bundledLinuxManifest = Validate(folder, nil);",
            "supersededLinuxPackages++",
            "ONFKernariumLinuxPackageFingerprint",
            "旧外置 Linux 紧凑包已停用",
            "同设备、同构建的旧导入包不会出现在启动列表",
        ):
            self.assertIn(token, MAIN)

    def test_apple_input_cache_only_reuses_exact_three_plan(self) -> None:
        for token in (
            'ONFKernariumLinuxCompactComponentPlan = @"compact-linux-exact-three"',
            "if (!IPSWUsesExactComponentPlan(record) || [components count] != plan.count)",
            "!IPSWUsesExactComponentPlan(record) ||",
            "不会复用完整 19 项缓存",
            "record[@\"componentPlan\"] = ONFKernariumLinuxCompactComponentPlan;",
            '@"manifestSHA384": @"2822c463',
            '@"manifestSHA384": @"f88a1e6d',
            '@"manifestSHA384": @"29a745ad',
            "NSData *transferDigest = nil;",
            "&transferDigest, &verifyError",
            '@"manifestSHA384": expectedManifestDigest,',
            '@"transferSHA384": transferDigestHex,',
            "(usesAEA ? [transferDigestHex isEqual:expectedManifestDigest]",
            "![transferDigestHex isEqual:expectedManifestDigest]",
        ):
            self.assertIn(token, APPLE_INPUTS)
        self.assertNotIn('record[@"componentPlan"] = IPSWCompactLinuxComponentPlan', APPLE_INPUTS)

    def test_compact_linux_uses_only_its_three_required_apple_members(self) -> None:
        for token in (
            'IPSWCompactLinuxComponentPlan = @"compact-linux-exact-three"',
            'return @[@"DeviceTree", @"Cryptex1,SystemOS", @"OS"];',
            "IPSWComponentsForComponentPlan",
            "if (IPSWUsesExactComponentPlan(record)) return required;",
        ):
            self.assertIn(token, REQUIRED)
        self.assertIn(
            "IPSWComponentsForComponentPlan(record, required, manifest)", RANGE
        )


if __name__ == "__main__":
    unittest.main()
