"""Fail-closed source checks for the exact stock XR IPSW staging path."""

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "firmware/ios/FirmwareCatalog.json").read_text(encoding="utf-8"))
MAIN = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")
HOME = (ROOT / "firmware/ios/FirmwareHome.inc").read_text(encoding="utf-8")
MODERN = (ROOT / "firmware/ios/ModernFirmwareBackend.inc").read_text(encoding="utf-8")
DOWNLOADS = (ROOT / "firmware/ios/IPSWDownloads.inc").read_text(encoding="utf-8")
LOCAL_STAGE = (ROOT / "firmware/ios/IPSWLocalStage.inc").read_text(encoding="utf-8")
TASKS = (ROOT / "firmware/ios/IPSWTasks.inc").read_text(encoding="utf-8")


class StockIOS18XRStagingContractTests(unittest.TestCase):
    def test_catalog_is_bound_to_the_exact_apple_xr_restore(self) -> None:
        entries = [item for item in CATALOG["firmwares"] if item.get("build") == "22H401"]
        self.assertEqual(len(entries), 1)
        record = entries[0]
        self.assertEqual(
            (record["device"], record["board"], record["version"]),
            ("iPhone11,8", "n841ap", "18.7.13"),
        )
        self.assertEqual(
            record["url"],
            "https://updates.cdn-apple.com/2026WinterFCS/51681690-e863-4114-baca-7e373222f6c2/"
            "iPhone11,8_18.7.13_22H401_Restore.ipsw",
        )
        self.assertEqual(record["size"], 8_683_862_315)
        self.assertRegex(record["sha256"], r"\A[0-9a-f]{64}\Z")
        self.assertEqual(record["buildManifestSHA256"],
                         "04781857cb64b59ea685e3cacb7bc24e70591185f5fedf3ff92615e4883294fc")

    def test_catalog_plans_staging_roles_without_claiming_boot(self) -> None:
        record = next(item for item in CATALOG["firmwares"] if item.get("build") == "22H401")
        required = {
            "KernelCache", "DeviceTree", "StaticTrustCache", "Cryptex1,SystemTrustCache",
            "OS", "Cryptex1,SystemOS", "iBoot", "LLB", "iBSS", "iBEC", "SEP",
            "AOP", "AVE", "Ap,SystemVolumeCanonicalMetadata", "SystemVolume",
            "Cryptex1,SystemVolume", "Cryptex1,AppOS", "Cryptex1,AppTrustCache",
            "Cryptex1,AppVolume",
        }
        self.assertEqual(set(record["components"]), required)
        # The staging record must never be a boot admission receipt.
        self.assertNotIn("bootable", record)
        self.assertNotIn("appleBootAuthorizationVerified", record)
        self.assertIn("IPSWLocalFirmwareCatalog()", (ROOT / "firmware/ios/IPSWLocalStage.inc").read_text(encoding="utf-8"))

    def test_the_same_admission_predicate_drives_launch_and_home_affordance(self) -> None:
        self.assertIn("ONFModernRouteForManifest(manifest) != ONFModernRouteVirt", MODERN)
        self.assertIn("switch (ONFModernRouteForManifest(manifest))", MODERN)
        self.assertIn("if (ONFModernIsStockIOS18XR(manifest))", MODERN)
        self.assertIn("return nil;", MODERN)
        self.assertIn("ONFModernLaunchAdmissionClosed(manifest)", MAIN)
        self.assertIn("if (!admissionClosed) launch =", MAIN)
        self.assertIn("admissionClosed ? @\"lock.shield\" : @\"play.rectangle.fill\"", MAIN)
        self.assertIn("card.enabled = action != nil;", HOME)
        self.assertIn("columns = [columns arrayByAddingObject:chevron]", HOME)
        self.assertIn("UIAccessibilityTraitStaticText", HOME)

    def test_kernarium_userspace_format_is_explicitly_outside_apple_admission(self) -> None:
        admission = MODERN.split("static BOOL ONFModernLaunchAdmissionClosed", 1)[1].split("}", 1)[0]
        self.assertIn('if ([manifest[@"format"] isEqual:@4]) return NO;', admission)
        self.assertIn("return ONFModernRouteForManifest(manifest) != ONFModernRouteVirt;", admission)
        self.assertNotIn('manifest[@"format"] isEqual:@2', admission)
        self.assertNotIn('manifest[@"format"] isEqual:@3', admission)
        classifier = MODERN.split("static ONFModernRoute ONFModernRouteForManifest", 1)[1].split("}", 1)[0]
        self.assertIn('if ([manifest[@"format"] isEqual:@4]) return ONFModernRouteKernariumLinux;', classifier)
        self.assertIn('if ([manifest[@"format"] isEqual:@3]) return ONFModernRouteVResearchPending;', classifier)
        self.assertIn('if (ONFModernIsStockIOS18XR(manifest)) return ONFModernRouteStockXRPending;', classifier)
        self.assertIn('if (ONFModernIsStockIPadOS17(manifest)) return ONFModernRouteStockIPadPending;', classifier)

    def test_catalog_and_import_views_show_resolved_version_identity_not_old_source_name(self) -> None:
        self.assertIn("static NSString *IPSWRecordDisplayTitle", DOWNLOADS)
        self.assertIn('entry[@"device"]', DOWNLOADS)
        self.assertIn('entry[@"board"]', DOWNLOADS)
        self.assertIn('entry[@"version"]', DOWNLOADS)
        self.assertIn('entry[@"build"]', DOWNLOADS)
        self.assertIn('cell.textLabel.text = IPSWRecordDisplayTitle(item, self.catalog);', DOWNLOADS)
        self.assertIn('if (section == 0) return IPSWRecordDisplayTitle(self.record, self.catalog);', DOWNLOADS)
        self.assertNotIn('URLByAppendingPathComponent:@"3.1.3"', DOWNLOADS)
        self.assertIn('for (NSString *key in @[@"name", @"device", @"board", @"version", @"build",', TASKS)
        self.assertIn('resolved[@"folder"] = record[@"folder"]', LOCAL_STAGE)
        self.assertNotIn('resolved[@"name"] = record[@"name"]', LOCAL_STAGE)

    def test_progress_banner_names_the_active_transfer_and_cannot_show_old_generation_first(self) -> None:
        self.assertIn('if (notification.object == manager) self.lastUpdateWasGeneration = NO;', DOWNLOADS)
        self.assertIn('BOOL showGeneration = !manager.busy && (generation.busy ||', DOWNLOADS)
        self.assertIn('IPSWRecordDisplayTitle(activeRecord, self.catalog)', DOWNLOADS)
        self.assertIn('self.progressBar.progress = showGeneration ? generation.fraction : manager.fraction;', DOWNLOADS)

    def test_selected_modern_ipsw_mismatch_cannot_fall_through_to_legacy_extractor(self) -> None:
        self.assertIn('BOOL expectsModern = IPSWRequiredComponents(record).count > 0', LOCAL_STAGE)
        self.assertIn('if (expectsModern && error)', LOCAL_STAGE)
        self.assertIn('所选固件与 IPSW 清单版本不符，未转入旧版设备准备', LOCAL_STAGE)

    def test_cached_receipts_offer_full_body_reverification_before_any_boot_claim(self) -> None:
        self.assertIn("IPSWRangeVerifyReceiptPayload(folder, record, receipt", DOWNLOADS)
        range_source = (ROOT / "firmware/ios/IPSWRangeDownload.inc").read_text(encoding="utf-8")
        self.assertIn("pinnedManifestHash", range_source)
        self.assertIn("IPSWRangeVerifyZIPMember", range_source)
        self.assertIn("IPSWRangeFetchMember(url, archive, componentDirectory, zipMember, componentDigest", range_source)
        self.assertIn("NSProgress *cachedVerificationTask", DOWNLOADS)
        self.assertIn("controller.cachedVerificationTask != task", DOWNLOADS)
        self.assertIn("size_t requested = (size_t)MIN(size - total, chunkSize)",
                      (ROOT / "firmware/ios/IPSWRangeDownload.inc").read_text(encoding="utf-8"))
        self.assertIn("@\"重新校验暂存组件\"", DOWNLOADS)
        self.assertIn("@\"从 Apple 重新复核并修复组件\"", DOWNLOADS)
        self.assertIn("Apple 启动授权验证仍未接通", DOWNLOADS)
        self.assertIn("Apple 启动授权尚未验证 · 启动已关闭", MAIN)


if __name__ == "__main__":
    unittest.main()
