#!/usr/bin/env python3
"""Source contract for iDroidmony's cache-repair provisioning handshake."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = (ROOT / "firmware/ios/IDroidmonyRuntime.mm").read_text(encoding="utf-8")
HOST_STATUS = (ROOT / "firmware/ios/HostRuntimeStatus.h").read_text(encoding="utf-8")
MAIN = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")
BATTERY_WIRE = (ROOT / "firmware/ios/HostBatteryWire.h").read_text(encoding="utf-8")


def section(source: str, start: str, end: str) -> str:
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


class IDroidmonyRuntimeContractTests(unittest.TestCase):
    def test_provisioning_thread_runs_for_prepared_and_unprepared_receipts(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        self.assertIn(
            'std::thread([self] { [self provisioningLoop]; }).detach();',
            worker,
        )
        self.assertNotIn("if (_appleInputs.count == 3)", worker)
        self.assertNotIn(
            "if (_appleInputs.count == 3)\n"
            "        std::thread([self] { [self provisioningLoop]; }).detach();",
            worker,
        )

    def test_guest_ready_handshake_precedes_upload_and_prepared_receipt(self) -> None:
        provisioning = section(ADAPTER, "- (void)provisioningLoop {", "@end\n\nextern \"C\"")
        ready = provisioning.index("ReadProvisioningReady(descriptor, consoleCanceled")
        acknowledge = provisioning.index("AcknowledgeProvisioningReady(descriptor, guestState")
        upload = provisioning.index("memcpy(header, \"KFPROV01\", 8);")
        self.assertLess(ready, acknowledge)
        self.assertLess(acknowledge, upload)
        self.assertIn("static BOOL ReadProvisioningReady(int descriptor", ADAPTER)
        self.assertIn('memcmp(ready, "KFREADY1", 8)', ADAPTER)
        self.assertIn("std::chrono::steady_clock::now() + std::chrono::seconds(30)", ADAPTER)
        self.assertIn("guestState > 1", provisioning)
        self.assertNotIn("legacy", provisioning.lower())

    def test_missing_host_inputs_observe_ctl_and_service_guest_cache_repair(self) -> None:
        provisioning = section(
            ADAPTER,
            "- (void)provisioningLoop {",
            "[self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseVerifying",
        )
        self.assertIn("if (appleInputs.count != 3)", provisioning)
        self.assertNotIn("if (appleInputs.count == 0)", provisioning)
        self.assertIn('ConnectUnixSocket(@"snd", consoleCanceled, 0.0)', provisioning)
        self.assertIn("_panelFrameReceived.load()", provisioning)
        self.assertIn("IDroidmonyForgetPreparedDataDisk(_dataDisk);", provisioning)
        self.assertIn(
            "ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs",
            provisioning,
        )
        self.assertIn("dispatch_sync(dispatch_get_main_queue(), ^{", provisioning)
        self.assertIn("kernariumLinuxCacheRepairInputsRequired:", provisioning)
        self.assertIn("completionClaim->compare_exchange_strong", provisioning)
        self.assertIn(
            "!replyReceived || repairError || repairInputs.count != 3",
            provisioning,
        )
        self.assertIn("appleInputs = repairInputs;", provisioning)
        self.assertIn("ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB)", provisioning)
        self.assertIn("ONFKernariumLinuxProvisioningPhaseAlreadyPrepared", provisioning)

        connect = provisioning.index('ConnectUnixSocket(@"snd", consoleCanceled, 0.0)')
        panel = provisioning.index("_panelFrameReceived.load()", connect)
        sleep = provisioning.index("std::this_thread::sleep_for", panel)
        self.assertLess(connect, panel)
        self.assertLess(panel, sleep)

        forget = provisioning.index("IDroidmonyForgetPreparedDataDisk(_dataDisk);")
        request = provisioning.index(
            "ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs",
            forget,
        )
        selector = provisioning.index("kernariumLinuxCacheRepairInputsRequired:", request)
        self.assertLess(forget, request)
        self.assertLess(request, selector)

    def test_existing_inputs_still_skip_upload_when_guest_directly_opens_panel(self) -> None:
        provisioning = section(
            ADAPTER,
            "- (void)provisioningLoop {",
            "[self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseTransferring",
        )
        waiting = section(
            provisioning,
            "正在等待 Linux 客体连接 provisioning console",
            "if (descriptor < 0) return;",
        )
        connect = waiting.index('ConnectUnixSocket(@"snd", consoleCanceled, 0.0)')
        panel = waiting.index("_panelFrameReceived.load()", connect)
        prepared = waiting.index(
            "ONFKernariumLinuxProvisioningPhaseAlreadyPrepared",
            panel,
        )
        stop = waiting.index("return;", prepared)
        self.assertLess(connect, panel)
        self.assertLess(panel, prepared)
        self.assertLess(prepared, stop)

    def test_repair_wait_is_cancellable_and_never_reads_a_late_completion(self) -> None:
        provisioning = section(
            ADAPTER,
            "- (void)provisioningLoop {",
            "[self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseVerifying",
        )
        self.assertIn("while (!consoleCanceled())", provisioning)
        self.assertIn("dispatch_semaphore_wait(", provisioning)
        self.assertIn("if (!replyReceived || repairError || repairInputs.count != 3)", provisioning)
        self.assertIn("if (!consoleCanceled())", provisioning)
        self.assertIn("close(descriptor);", provisioning)

    def test_receipt_invalidation_uses_the_shared_prepared_plist(self) -> None:
        helpers = section(
            ADAPTER,
            "static NSString *IDroidmonyPreparedDataDiskGUID",
            "static BOOL CreateSparseDataDiskIfMissing",
        )
        self.assertIn("512 + 56", helpers)
        self.assertIn('@"Kernarium-Linux-Prepared.plist"', helpers)
        self.assertIn("NSPropertyListXMLFormat_v1_0", helpers)
        self.assertIn("NSDataWritingAtomic", helpers)
        self.assertIn("NSFilePosixPermissions: @(0600)", helpers)
        self.assertIn("[remaining removeObjectForKey:guid]", helpers)

    def test_worker_reopen_guard_is_preserved(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        self.assertIn("_workerRequiresReopen = YES;", worker)
        self.assertIn("const char *createError = _engine->create(&configuration);", worker)
        self.assertLess(
            worker.index("_workerRequiresReopen = YES;"),
            worker.index("_engine->create(&configuration)"),
        )
        self.assertLess(worker.index("_engine->keepLoaded = true;"),
                        worker.index("_engine->create(&configuration)"))
        self.assertIn("if (handle && !keepLoaded) dlclose(handle);", ADAPTER)

    def test_reports_jit_address_space_and_guest_reset_as_distinct_failures(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        jit_check = worker.index("return IDroidmonyError(ONFIDroidmonyJITErrorCode, ONFIDroidmonyJITFailureDetail(")
        engine_create = worker.index("const char *createError = _engine->create(&configuration);")
        engine_run = worker.index("const int status = _engine->run();")
        reset_check = worker.index("ONFIDroidmonyRawExitStatusKey: @(status)")
        self.assertLess(jit_check, engine_create)
        self.assertLess(engine_create, engine_run)
        self.assertLess(engine_run, reset_check)
        jit_call = worker.index("_engine->jit(jitBytes, &_jitRX, &_jitRW)")
        no_space_retry = worker.index("ONFIDroidmonyJITRetryCacheBytes(detail, jitBytes)")
        self.assertLess(jit_call, engine_create)
        self.assertLess(jit_call, no_space_retry)
        self.assertLess(no_space_retry, worker.index("jitBytes = smaller;", no_space_retry))
        self.assertIn('mach_error_string(KERN_NO_SPACE)', HOST_STATUS)
        self.assertIn("case 512ULL << 20: return 256ULL << 20;", HOST_STATUS)
        self.assertIn("case 256ULL << 20: return 128ULL << 20;", HOST_STATUS)
        self.assertIn('case 1: return @"客体请求重启（status=1）', HOST_STATUS)
        self.assertIn("宿主未闪退", HOST_STATUS)
        self.assertIn("宿主停止或客体关机", HOST_STATUS)
        self.assertIn("ONFIDroidmonyGuestStopDetail(status, stopRequested, reason)", worker)
        self.assertIn("ONFIDroidmonyHostStopRequestedKey: @(stopRequested)", worker)
        self.assertIn("details[ONFIDroidmonyGuestStopReasonKey] = reason;", worker)
        self.assertIn("ReadLinuxConsoleStopReason(consoleDescriptor, consoleStart)", worker)
        self.assertLess(worker.index('const int consoleDescriptor = open(configuration.serial'),
                        worker.index("const char *createError = _engine->create(&configuration);"))
        self.assertLess(worker.index("const int status = _engine->run();"),
                        worker.index("ReadLinuxConsoleStopReason(consoleDescriptor, consoleStart)"))
        self.assertNotIn('O_TRUNC', worker[worker.index('const int consoleDescriptor = open(configuration.serial'):])
        self.assertIn("_stopRequested.load()", worker)
        self.assertIn("_stopRequested.store(true);", ADAPTER)
        self.assertIn('host-stop-requested', worker)
        self.assertIn("_runEntered.store(true);", worker)
        self.assertIn("_runEntered.load()", section(ADAPTER, "- (BOOL)shutdown {", "@end\n\nextern \"C\" id<ONFGuestRuntimeBackend>"))
        self.assertIn("return NO;", section(ADAPTER, "- (BOOL)cancelPendingStart {", "- (BOOL)shutdown {"))

    def test_only_pre_create_mapping_exhaustion_allows_manual_retry(self) -> None:
        retry = section(ADAPTER, "- (BOOL)canRetryLaunchInProcess {", "- (NSString *)hostVulkanStatus")
        self.assertIn("_runReturned.load() && _retryAfterMappingFailure.load() && !IDroidmonyRequiresReopen", retry)
        self.assertEqual(ADAPTER.count("_retryAfterMappingFailure.store(ONFIDroidmonyJITNoSpace(detail));"), 1)
        stopped = section(MAIN, "- (void)engineStopped:", "- (void)memoryWarning:")
        self.assertIn("if (canRetry && stopFinalized)", stopped)
        self.assertIn("[self.skin removeFromSuperview];", stopped)
        self.assertIn("self.started = NO;", stopped)
        self.assertNotIn("[self start:", stopped)

    def test_foreground_does_not_resume_a_manual_pause(self) -> None:
        background = section(MAIN, "- (void)background {", "- (void)foreground {")
        self.assertLess(background.index("[self.guestBackend pause]"),
                        background.index("self.pausedForBackground = YES;"))
        foreground = section(MAIN, "- (void)foreground {", "@interface FirmwareApp")
        self.assertIn("self.pausedForBackground && self.paused && !self.poweredOff && [self.guestBackend resume]", foreground)
        self.assertIn("HOST-RUNTIME-FOREGROUND", foreground)
        toggle = section(MAIN, "- (void)togglePause {", "- (void)importIPA {")
        self.assertIn("self.pausedForBackground = NO;", toggle)
        stop = section(ADAPTER, "- (BOOL)shutdown {", "@end\n\nextern \"C\"")
        self.assertLess(stop.index("_engine->stop();"), stop.index("_engine->hold(0);"))

    def test_host_vulkan_is_opt_in_and_requires_a_compatible_packaged_driver(self) -> None:
        driver = section(
            ADAPTER,
            "static NSString *IDroidmonyHostVulkanDriverPath(NSString **failure)",
            "static NSString *IDroidmonyPreparedDataDiskGUID",
        )
        self.assertIn("@available(iOS 26.0, *)", driver)
        self.assertIn("supportsFamily:MTLGPUFamilyMetal4", driver)
        self.assertIn('KosmicKrisp.framework/KosmicKrisp', driver)
        self.assertIn("if (RegularReadableFile(driverURL)) return driverURL.path;", driver)
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        self.assertIn("if (_hostVulkanEnabled)", worker)
        self.assertIn("configuration.apart = _ram != nullptr;", worker)
        self.assertIn("IDroidmonyVulkanStatus::DriverUnavailable", worker)
        self.assertIn("IDroidmonyVulkanStatus::ApertureRejected", worker)
        self.assertIn("configuration.vulkan = hostVulkanDriverPath.fileSystemRepresentation;", worker)
        accepted = worker.index("_hostVulkanStatus.store(IDroidmonyVulkanStatus::DriverPassedToEngine)")
        self.assertLess(worker.index("if (createError)"), accepted)
        self.assertLess(accepted, worker.index("const int status = _engine->run();"))
        self.assertNotIn("IDroidmonyHostVulkanDriverPath(", ADAPTER.split("extern \"C\" id<ONFGuestRuntimeBackend>")[-1])
        metal = section(ADAPTER, "static BOOL IDroidmonyMetalApertureWorks", "static bool LoadSymbol")
        self.assertEqual(metal.count("copyFromBuffer:"), 2)
        self.assertIn("3 * NSEC_PER_SEC", metal)
        self.assertIn("vm_deallocate", metal)
        settings = section(MAIN, "- (void)hostVulkanSwitchChanged:(UISwitch *)sender {", "- (void)refreshStatus:(NSTimer *)timer")
        self.assertIn('setBool:self.hostVulkanEnabled forKey:@"ONFIDroidmonyHostVulkanEnabled"', settings)
        self.assertIn('boolForKey:@"ONFIDroidmonyHostVulkanEnabled"]', MAIN)
        self.assertIn("_hostVulkanEnabled = hostVulkanEnabled && guestGPUPayloadVerified", ADAPTER)
        self.assertIn("if (!_guestGPUPayloadVerified)", ADAPTER)
        self.assertIn("guestGPUPayloadVerified:configuration.idroidmonyGuestGPUPayloadVerified != 0", ADAPTER)
        self.assertIn("configuration.idroidmonyGuestGPUPayloadVerified = idroidmonyLinux &&", MAIN)
        self.assertIn("settings.guestGPUPayloadVerified =", MAIN)
        self.assertIn('toggle.enabled = [row[@"enabled"] boolValue];', MAIN)
        self.assertIn("未包含已验证的 iDroid vGPU / Metal payload", MAIN)

    def test_host_battery_uses_i_droid_idbt_abi_over_the_named_dev_console(self) -> None:
        self.assertIn('ConnectUnixSocket(port, canceled, 120.0)', ADAPTER)
        battery = section(ADAPTER, "static void IDroidmonyBatteryLoop(", "}  // namespace")
        self.assertIn('NSString *batterySocket = @"dev";', ADAPTER)
        self.assertIn('IDBT report sent percent=%d status=%d plugged=%d', battery)
        self.assertIn("std::chrono::seconds(15)", battery)
        self.assertIn("IDroidmonyHostBatteryReport()", battery)
        self.assertIn("ONFHostBatteryReportEncode(record, &report)", ADAPTER)
        self.assertIn("ONFHostBatteryMagic = UINT32_C(0x54424449)", BATTERY_WIRE)
        self.assertIn("ONFHostBatteryWireRecordSize = 4 + sizeof(ONFHostBatteryReport)", BATTERY_WIRE)
        self.assertIn("configuration.ports[2] = \"dev\";", ADAPTER)
        self.assertNotIn('ConnectUnixSocket(@"ctl"', battery)
        self.assertNotIn('ConnectUnixSocket(@"snd"', battery)
        self.assertLess(ADAPTER.index("static int ConnectUnixSocket"),
                        ADAPTER.index("static void IDroidmonyBatteryLoop"))
        self.assertLess(ADAPTER.index('std::thread([self, batterySocket]'),
                        ADAPTER.index('IDroidmonyLog("dm_create succeeded; entering dm_run")'))

    def test_panel_can_disconnect_after_a_valid_frame(self) -> None:
        runtime_status = section(ADAPTER, "- (BOOL)isReady {", "- (void)publish:")
        self.assertIn("_panelConnected.load() && _panelFrameReceived.load()", runtime_status)
        self.assertIn("- (BOOL)hasReceivedDisplayFrame { return _panelFrameReceived.load(); }", runtime_status)
        self.assertIn("当前面板未就绪", HOST_STATUS)

    def test_kernel_command_line_enables_drmy_jit(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        self.assertIn("drmy.jit=1", worker)
        self.assertIn("rdinit=/init", worker)

    def test_detailed_accounting_is_opt_in_without_disabling_console(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        self.assertIn('getenv("OLDNEW_FIRMWARE_PERF_ACCOUNTING")', worker)
        self.assertIn('strcmp(accounting, "off") ? 5 : 0;', worker)
        self.assertIn("configuration.serial = _serialURL.fileSystemRepresentation;", worker)

    def test_ios_unix_socket_sets_close_on_exec_portably(self) -> None:
        connect = section(ADAPTER, "static int ConnectUnixSocket", "}  // namespace")
        self.assertNotIn("SOCK_CLOEXEC", connect)
        self.assertIn("socket(AF_UNIX, SOCK_STREAM, 0)", connect)
        self.assertIn("fcntl(descriptor, F_SETFD, FD_CLOEXEC)", connect)
        self.assertLess(
            connect.index("socket(AF_UNIX, SOCK_STREAM, 0)"),
            connect.index("fcntl(descriptor, F_SETFD, FD_CLOEXEC)"),
        )


if __name__ == "__main__":
    unittest.main()
