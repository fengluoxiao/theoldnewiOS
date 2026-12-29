from __future__ import annotations

import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
MAIN_PATH = ROOT / "firmware/ios/main.m"
BACKEND_PATH = ROOT / "firmware/ios/ModernFirmwareBackend.inc"
ASSEMBLER_PATH = ROOT / "firmware/ios/ModernGuestPackage.inc"
UI_PATH = ROOT / "firmware/ios/IPSWDownloads.inc"
RANGE_PATH = ROOT / "firmware/ios/IPSWRangeDownload.inc"
LOCAL_STAGE_PATH = ROOT / "firmware/ios/IPSWLocalStage.inc"
TASKS_PATH = ROOT / "firmware/ios/IPSWTasks.inc"
BUILD_PATH = ROOT / "scripts/firmware/build.py"
DOC_PATH = ROOT / "docs/modern-guest-prepared-inputs.md"


def objc_method(source: str, selector: str, next_selector: str) -> str:
    start = source.find(selector)
    if start < 0:
        raise AssertionError(f"Objective-C method not found: {selector}")
    end = source.find(next_selector, start + len(selector))
    if end < 0:
        raise AssertionError(f"following Objective-C method not found: {next_selector}")
    return source[start:end]


class ModernGuestPackageContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = MAIN_PATH.read_text(encoding="utf-8")
        cls.backend = BACKEND_PATH.read_text(encoding="utf-8")
        cls.assembler = ASSEMBLER_PATH.read_text(encoding="utf-8")
        cls.ui = UI_PATH.read_text(encoding="utf-8")
        cls.range_download = RANGE_PATH.read_text(encoding="utf-8")
        cls.local_stage = LOCAL_STAGE_PATH.read_text(encoding="utf-8")
        cls.tasks = TASKS_PATH.read_text(encoding="utf-8")
        cls.build = BUILD_PATH.read_text(encoding="utf-8")
        cls.docs = DOC_PATH.read_text(encoding="utf-8")

    def test_unvalidated_prepared_input_assembler_is_not_shipped_as_a_modern_boot_flow(self):
        self.assertIn('#import "ModernFirmwareBackend.inc"', self.main)
        self.assertNotIn('#import "ModernGuestPackage.inc"', self.main)
        self.assertIn("static NSURL *ONFModernCreateGuestPackage(", self.assembler)

    def test_modern_prepare_screen_never_asks_the_user_to_supply_a_five_file_bundle(self):
        preparation_screen = self.ui.split("@interface IPSWDownloadsController", 1)[0]
        self.assertNotIn("UIDocumentPickerDelegate", preparation_screen)
        self.assertNotIn("choosePreparedInputs", preparation_screen)
        self.assertNotIn("ONFModernCreateGuestPackage(readable, record, &problem)", preparation_screen)
        self.assertIn("此系统暂不能启动", preparation_screen)
        self.assertIn("继续暂存官方组件", preparation_screen)
        self.assertIn("无需手工准备其他文件", preparation_screen)

        section_action = objc_method(
            preparation_screen,
            "- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:",
            "@end",
        )
        self.assertIn("if (IPSWIsComponentRecord(self.record))", section_action)
        self.assertIn("reverifyStagedComponents", section_action)
        self.assertIn("IPSWRangeVerifyReceiptPayload(folder, record, receipt", preparation_screen)
        self.assertIn("beginComponentDownload:self.record", preparation_screen)
        self.assertIn("NSProgress *cachedVerificationTask", preparation_screen)
        self.assertIn("[self.cachedVerificationTask cancel]", preparation_screen)
        self.assertIn("revision == IPSWRangeStagingRevision", preparation_screen)
        self.assertNotIn("choosePreparedInputs", section_action)

    def test_preparation_page_does_not_treat_download_or_assembly_as_guest_boot(self):
        self.assertIn("Apple 启动授权验证尚未接通", self.ui)
        self.assertIn("Apple 启动授权验证", self.ui)
        self.assertNotIn("导入并组装已准备的五件套", self.ui)
        self.assertIn('guestBootVerified":@NO', self.assembler)
        self.assertIn('inputsValidated":@YES', self.assembler)
        self.assertNotIn('guestBootVerified":@YES', self.assembler)

    def test_catalog_component_download_leaves_the_manifest_used_by_preparation_navigation(self):
        self.assertIn('URLByAppendingPathComponent:@"extracted" isDirectory:YES', self.range_download)
        self.assertIn('URLByAppendingPathComponent:@"BuildManifest.plist"', self.range_download)
        self.assertIn('IPSWRangeInstallManifestCopy(manifestURL, folder, data, error)', self.range_download)
        downloads_ui = self.ui[self.ui.index("@interface IPSWDownloadsController"):]
        row_action = objc_method(
            downloads_ui,
            "- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:",
            "- (void)documentPicker:",
        )
        self.assertIn('[self showPreparation:item]', row_action)
        self.assertIn('URLByAppendingPathComponent:@"extracted"', row_action)

    def test_staged_component_retry_preserves_old_receipts_and_never_auto_upgrades(self):
        self.assertIn("if (!revision) return 1", self.tasks)
        self.assertIn('item[@"componentAttemptedRevision"] = @(IPSWRangeStagingRevision)', self.tasks)
        self.assertIn('self.record[@"componentStagingRevision"] = @(revision)', self.tasks)
        self.assertIn('IPSWRangeSHA256(manifest.bytes, manifest.length)', self.tasks)
        self.assertIn('componentDownloadError', self.tasks)
        self.assertIn('componentDownloadCanceled', self.tasks)
        self.assertIn('if (!problem && revision != IPSWRangeStagingRevision)', self.tasks)
        resume = objc_method(self.tasks, "- (void)resumePending", "- (void)finish:")
        self.assertNotIn("components-downloaded", resume)
        self.assertIn('beginComponentDownload:self.record', self.ui)

    def test_recovered_local_stage_replays_before_network_and_full_archive_wins(self):
        self.assertIn('restoreCompletedComponentStage:(NSDictionary *)item', self.tasks)
        self.assertIn('IPSWHasLocalArchive(item)', self.tasks)
        self.assertIn('[self extractRecord:item];', self.tasks)
        self.assertIn('IPSWHasLocalArchive(metadata)', self.tasks)
        resume = objc_method(self.tasks, "- (void)resumePending", "- (void)finish:")
        self.assertLess(resume.index('IPSWHasLocalArchive(item)'), resume.index('beginComponentDownload:item'))
        restore = objc_method(self.tasks, "- (BOOL)restoreCompletedComponentStage:", "- (void)resumePending")
        self.assertIn('components-downloaded', restore)
        self.assertIn('SaveIPSWRecord(folder, restored)', restore)
        self.assertIn('bootable', self.tasks)
        self.assertIn('IPSWRangeVerifyReceiptPayload', restore)
        self.assertIn('IPSWRangeVerifyReceiptPayload(folder, item, receipt', restore)
        self.assertIn('dispatch_get_global_queue(QOS_CLASS_UTILITY, 0)', restore)
        self.assertIn('IPSWRangeVerifyPlainFile', self.range_download)
        self.assertIn('IPSWRangeVerifyReceiptComponent', self.range_download)
        self.assertIn('IPSWRangeDigestData', self.range_download)
        self.assertIn('CC_SHA384_Init(&state->context.sha512)', self.range_download)
        self.assertIn('CC_SHA384_Update(&state->context.sha512', self.range_download)
        self.assertIn('CC_SHA512_Init(&state->context.sha512)', self.range_download)
        self.assertIn('static BOOL IPSWMemberSHA384Begin', self.range_download)
        self.assertIn('static NSData *IPSWMemberDigestFinalize', self.range_download)
        hash_fixtures = (ROOT / 'tests/firmware-ipsw-range-fixtures.py').read_text(encoding='utf-8')
        self.assertIn('hashlib.sha384(components[key]).digest()', hash_fixtures)
        self.assertIn('hashlib.sha512(components[key]).digest()', hash_fixtures)
        self.assertIn('IPSWRangeInstallManifestCopy', self.range_download)
        self.assertIn('IPSWRangeMemberPathUsesAEA', self.range_download)
        self.assertIn('IPSWRangeShouldDiscardResume', self.range_download)
        self.assertIn('verifiedDigest = IPSWRangeMemberPathUsesAEA(member[@"name"]) ? nil : expectedDigest',
                      self.range_download)
        self.assertIn('verifiedDigest = IPSWRangeEntryUsesAEA(entry) ? nil : expected', self.range_download)
        prepare_inspect = (ROOT / 'firmware/ios/IPSWPrepareInspect.inc').read_text(encoding='utf-8')
        self.assertIn('URLByAppendingPathComponent:@"components" isDirectory:YES', prepare_inspect)
        self.assertIn('URLByAppendingPathComponent:@"BuildManifest.plist"', prepare_inspect)
        self.assertIn('extracted 或 components', prepare_inspect)
        self.assertIn('@"AOP"', (ROOT / 'firmware/ios/IPSWRequiredComponents.inc').read_text(encoding='utf-8'))
        self.assertIn('@"AVE"', (ROOT / 'firmware/ios/IPSWRequiredComponents.inc').read_text(encoding='utf-8'))
        self.assertIn('"AOP"', hash_fixtures)
        self.assertIn('"AVE"', hash_fixtures)
        range_fixture = (ROOT / 'tests/firmware-ipsw-range.m').read_text(encoding='utf-8')
        self.assertIn('receipt[@"components"][@"AOP"]', range_fixture)
        self.assertIn('receipt[@"components"][@"AVE"]', range_fixture)
        self.assertIn('removeObjectForKey:@"folder"', self.tasks)
        self.assertIn('zipCRC32', self.local_stage)
        self.assertIn('zipCRC32', self.range_download)
        self.assertIn('IPSWRangeStagingRevision = 4', self.range_download)
        self.assertIn('number >= 3', self.tasks)
        self.assertIn('IPSWRangeReceiptEntryHasCRC(item)', self.tasks)
        self.assertIn('sameSizeCorruptTree', (ROOT / 'tests/firmware-ipsw-range.m').read_text(encoding='utf-8'))
        range_fixture = (ROOT / 'tests/firmware-ipsw-range.m').read_text(encoding='utf-8')
        for regression_case in (
            'missingOS', 'missingManifestExpanded', 'wrongMember', 'wrongFile', 'wrongIdentity',
            'osSidecar', 'divergentManifest', 'restagedLocalReceipt',
        ):
            self.assertIn(regression_case, range_fixture)
        self.assertIn('IPSWRangeCheckFreeSpace', self.local_stage)
        self.assertIn('IPSWRangeCheckFreeSpace', self.range_download)
        digest_parse = self.local_stage.index('NSData *expectedDigest = IPSWRangeDigestData(digest);')
        local_fetch = self.local_stage.index('IPSWLocalFetchMember(archiveURL, components, zipMember, expectedDigest')
        self.assertLess(digest_parse, local_fetch)
        self.assertIn('IPSWRangeStageMember(archiveURL, offset, finalURL, member, expectedDigest', self.local_stage)
        self.assertIn('IPSWRangeInstallManifestCopy(manifestURL, folder, manifestData, error)', self.local_stage)
        self.assertLess(
            self.local_stage.index('IPSWRangeInstallManifestCopy(manifestURL, folder, manifestData, error)'),
            self.local_stage.index('for (NSString *component in componentNames)'),
        )
        self.assertLess(
            self.range_download.index('IPSWRangeInstallManifestCopy(manifestURL, folder, data, error)'),
            self.range_download.index('for (NSString *component in components)'),
        )

    def test_complete_local_modern_ipsw_uses_component_staging_without_boot_authorization(self):
        self.assertIn('#import "IPSWLocalStage.inc"', self.tasks)
        self.assertIn('IPSWStageLocalArchive(archive, metadata, folder', self.tasks)
        self.assertIn('IPSWRangeSelectIdentity(build, candidate, &identityError)', self.local_stage)
        self.assertIn('IPSWRangeSHA256(manifestData.bytes, manifestData.length)', self.local_stage)
        self.assertIn('"source":@"local-ipsw"', self.local_stage)
        self.assertIn('@"appleBootAuthorizationVerified":@NO', self.local_stage)
        self.assertIn('@"bootable":@NO', self.local_stage)
        self.assertIn('ROOT/\'firmware/ios/IPSWLocalStage.inc\'', self.build)
        self.assertIn('IPSWRangeInstallManifestCopy(manifestURL, folder, manifestData, error)', self.local_stage)

    def test_apple_range_plain_digest_is_checked_while_aea_uses_zip_crc(self):
        digest_parse = self.range_download.index('NSData *componentDigest = IPSWRangeDigestData(digestValue);')
        member_fetch = self.range_download.index(
            'IPSWRangeFetchMember(url, archive, componentDirectory, zipMember, componentDigest')
        self.assertLess(digest_parse, member_fetch)
        self.assertIn('AEA1\'s manifest Digest is not the SHA-384 of its raw', self.range_download)
        self.assertIn('IPSWRangeMemberPathUsesAEA(member[@"name"]) ? nil : expectedDigest', self.range_download)
        self.assertIn('IPSWRangeEntryUsesAEA(entry) ? nil : expected', self.range_download)
        self.assertIn('IPSWRangeVerifyZIPMember(finalURL, member, expectedDigest', self.range_download)
        self.assertIn('IPSWRangeVerifyZIPMember(partURL, member, expectedDigest', self.range_download)
        self.assertIn('IPSWRangeStageMember(partURL, 0, finalURL, member, expectedDigest', self.range_download)
        self.assertIn('IPSWMemberDigestUpdate(&digest, bytes, produced)', self.range_download)
        self.assertIn(
            'if (captureTransferDigest)\n'
            '            IPSWMemberDigestUpdate(&transferDigest, buffer, (size_t)count);',
            self.range_download,
        )
        self.assertIn('*actualSHA384 = result;', self.range_download)
        range_fixture = (ROOT / 'tests/firmware-ipsw-range.m').read_text(encoding='utf-8')
        self.assertIn('NSData *actualSHA384 = nil;', range_fixture)
        self.assertIn('&actualSHA384, &componentError', range_fixture)

    def test_component_transfer_progress_is_not_reported_as_full_boot_preparation(self):
        self.assertIn('当前组件传输：%@', self.tasks)
        self.assertIn("components ? .1 + self.fraction * .35", self.tasks)
        self.assertIn("继续暂存官方组件", self.ui)

    def test_legacy_firmware_preparation_callback_is_retained(self):
        self.assertIn("IPSWPrepareAfterExtraction(ready)", self.tasks)
        self.assertIn("generate:self.record", self.ui)

    def test_abandoned_format_two_staging_is_recovered_before_serialized_assembly(self):
        self.assertIn("ONFModernRemoveAbandonedGuestPackageStaging(error)", self.assembler)
        self.assertIn("contentsOfDirectoryAtPath:library.path", self.assembler)
        self.assertIn('hasPrefix:@".format2-"', self.assembler)
        self.assertIn("removeItemAtURL:candidate", self.assembler)
        self.assertIn("[lock tryLock]", self.assembler)
        self.assertIn("@finally", self.assembler)
        self.assertIn("[lock unlock]", self.assembler)

    def test_input_schema_and_structural_guards_match_the_documented_contract(self):
        self.assertIn('descriptor[@"schema"] isEqual:@1', self.assembler)
        self.assertIn('descriptor[@"backend"] isEqual:@"aarch64-qemu-virt"', self.assembler)
        self.assertIn('@[@"firmware", @"variables", @"esp", @"os", @"systemOS"]', self.assembler)
        self.assertIn('descriptor[@"product"] isEqual:product', self.assembler)
        self.assertIn('descriptor[@"osVersion"] isEqual:version', self.assembler)
        self.assertIn('descriptor[@"build"] isEqual:build', self.assembler)
        self.assertIn('descriptor[@"machine"] isEqual:product', self.assembler)
        self.assertIn("ONFModernGuestTreeContainsSymlink(inputRoot, error)", self.assembler)
        self.assertIn("ONFModernValidateEFIBootApplication(esp, error)", self.assembler)
        self.assertIn('ONFModernValidateDiskInput(os, @"OS", error)', self.assembler)
        self.assertIn('ONFModernValidateDiskInput(systemOS, @"SystemOS", error)', self.assembler)
        self.assertIn("ONFModernValidateManifest(staging, manifest, &problem)", self.assembler)

    def test_space_error_uses_objective_c_byte_count_formatter_selector(self):
        self.assertIn("[NSByteCountFormatter stringFromByteCount:", self.assembler)
        self.assertEqual(self.assembler.count("countStyle:NSByteCountFormatterCountStyleFile"), 2)
        self.assertNotIn("NSByteCountFormatter.stringFromByteCount(", self.assembler)

    def test_docs_template_is_parseable_and_has_exact_required_file_keys(self):
        blocks = re.findall(r"```json\s*(.*?)\s*```", self.docs, flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        template = json.loads(blocks[0])
        self.assertEqual(template["schema"], 1)
        self.assertEqual(template["backend"], "aarch64-qemu-virt")
        self.assertEqual(
            set(template["files"]),
            {"firmware", "variables", "esp", "os", "systemOS"},
        )
        self.assertEqual(template["machine"], template["product"])
        for required_disclaimer in (
            "does **not** create UEFI firmware",
            "does not decrypt IPSW/AES/AEA content",
            "guestBootVerified=false",
            "does not authenticate the image",
        ):
            self.assertIn(required_disclaimer, self.docs)


if __name__ == "__main__":
    unittest.main()
