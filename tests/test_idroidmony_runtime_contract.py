#!/usr/bin/env python3
"""Source contract for iDroidmony's cache-repair provisioning handshake."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = (ROOT / "firmware/ios/IDroidmonyRuntime.mm").read_text(encoding="utf-8")
HOST_STATUS = (ROOT / "firmware/ios/HostRuntimeStatus.h").read_text(encoding="utf-8")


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

    def test_missing_host_inputs_observe_ctl_and_service_guest_cache_repair(self) -> None:
        provisioning = section(
            ADAPTER,
            "- (void)provisioningLoop {",
            "[self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseVerifying",
        )
        self.assertIn("if (appleInputs.count != 3)", provisioning)
        self.assertNotIn("if (appleInputs.count == 0)", provisioning)
        self.assertIn('ConnectUnixSocket(@"snd", consoleCanceled, 0.0)', provisioning)
        self.assertIn("_panelConnected.load()", provisioning)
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
        panel = provisioning.index("_panelConnected.load()", connect)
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
            "IDroidmonyForgetPreparedDataDisk(_dataDisk);",
        )
        connect = waiting.index('ConnectUnixSocket(@"snd", consoleCanceled, 0.0)')
        panel = waiting.index("_panelConnected.load()", connect)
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

    def test_reports_jit_address_space_and_guest_reset_as_distinct_failures(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        jit_check = worker.index("return IDroidmonyError(7, ONFIDroidmonyJITFailureDetail(")
        engine_create = worker.index("const char *createError = _engine->create(&configuration);")
        engine_run = worker.index("const int status = _engine->run();")
        reset_check = worker.index("return IDroidmonyError(9, ONFIDroidmonyRunExitDetail(status));")
        self.assertLess(jit_check, engine_create)
        self.assertLess(engine_create, engine_run)
        self.assertLess(engine_run, reset_check)
        self.assertEqual(worker.count("_engine->jit(jitBytes, &_jitRX, &_jitRW)"), 1)
        self.assertIn('mach_error_string(KERN_NO_SPACE)', HOST_STATUS)
        self.assertIn('case 1: return @"客体请求重启（status=1）', HOST_STATUS)
        self.assertIn('case 2: return @"iDroidmony 引擎异常退出（status=2）', HOST_STATUS)

    def test_panel_can_disconnect_after_a_valid_frame(self) -> None:
        runtime_status = section(ADAPTER, "- (BOOL)isReady {", "- (void)publish:")
        self.assertIn("_panelConnected.load() && _panelFrameReceived.load()", runtime_status)
        self.assertIn("- (BOOL)hasReceivedDisplayFrame { return _panelFrameReceived.load(); }", runtime_status)
        self.assertIn("当前面板未就绪", HOST_STATUS)

    def test_kernel_command_line_enables_drmy_jit(self) -> None:
        worker = section(ADAPTER, "- (NSError *)runOnWorker {", "- (BOOL)displayInfoWidth:")
        self.assertIn("drmy.jit=1", worker)
        self.assertIn("rdinit=/init", worker)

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
