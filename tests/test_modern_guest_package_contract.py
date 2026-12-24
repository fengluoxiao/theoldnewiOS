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
        cls.docs = DOC_PATH.read_text(encoding="utf-8")

    def test_production_assembler_is_included_after_shared_format_two_helpers(self):
        backend_include = '#import "ModernFirmwareBackend.inc"'
        assembler_include = '#import "ModernGuestPackage.inc"'
        self.assertIn(backend_include, self.main)
        self.assertIn(assembler_include, self.main)
        self.assertLess(self.main.index(backend_include), self.main.index(assembler_include))
        self.assertIn("static NSURL *ONFModernCreateGuestPackage(", self.assembler)

    def test_modern_prepare_action_selects_a_folder_and_calls_the_assembler(self):
        self.assertIn("<UIDocumentPickerDelegate>", self.ui)
        self.assertIn('initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen', self.ui)

        section_action = objc_method(
            self.ui,
            "- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:",
            "- (void)choosePreparedInputs",
        )
        self.assertIn("IPSWRequiredComponents(self.record).count", section_action)
        self.assertIn("[self choosePreparedInputs]", section_action)

        pick_method = objc_method(
            self.ui,
            "- (void)choosePreparedInputs",
            "- (void)documentPicker:",
        )
        self.assertIn("picker.delegate = self", pick_method)
        self.assertIn("presentViewController:picker", pick_method)

        import_method = objc_method(
            self.ui,
            "- (void)documentPicker:(UIDocumentPickerViewController *)controller\n didPickDocumentsAtURLs:",
            "@end",
        )
        self.assertIn("dispatch_get_global_queue(QOS_CLASS_UTILITY", import_method)
        self.assertIn("startAccessingSecurityScopedResource", import_method)
        self.assertIn("coordinateReadingItemAtURL:source", import_method)
        self.assertIn("ONFModernCreateGuestPackage(readable, record, &problem)", import_method)
        self.assertIn("stopAccessingSecurityScopedResource", import_method)
        self.assertIn("客体启动尚未验证", import_method)
        self.assertIn("guestBootVerified", self.assembler)
        self.assertNotIn("start:package", import_method)

    def test_preparation_page_does_not_treat_download_or_assembly_as_guest_boot(self):
        self.assertIn("不会从 IPSW 自行生成 UEFI", self.ui)
        self.assertIn("下载完成不可启动", self.ui)
        self.assertIn("这不代表 Apple 系统已启动", self.ui)
        self.assertIn('guestBootVerified":@NO', self.assembler)
        self.assertIn('inputsValidated":@YES', self.assembler)
        self.assertNotIn('guestBootVerified":@YES', self.assembler)

    def test_catalog_component_download_leaves_the_manifest_used_by_preparation_navigation(self):
        self.assertIn('URLByAppendingPathComponent:@"extracted" isDirectory:YES', self.range_download)
        self.assertIn('URLByAppendingPathComponent:@"BuildManifest.plist"', self.range_download)
        self.assertIn('copyItemAtURL:manifestURL toURL:manifestCopy', self.range_download)
        downloads_ui = self.ui[self.ui.index("@interface IPSWDownloadsController"):]
        row_action = objc_method(
            downloads_ui,
            "- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:",
            "- (void)documentPicker:",
        )
        self.assertIn('[self showPreparation:item]', row_action)
        self.assertIn('URLByAppendingPathComponent:@"extracted"', row_action)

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
