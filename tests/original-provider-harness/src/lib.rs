//! Tests the production provider policy, not iOS framework behavior.
#![allow(dead_code)]

struct HostDylib {
    path: &'static str,
    aliases: &'static [&'static str],
    class_exports: &'static [&'static [(&'static str, u32)]],
    function_exports: &'static [&'static [(&'static str, u32)]],
    constant_exports: &'static [&'static [(&'static str, u32)]],
}

static UI: HostDylib = HostDylib {
    path: "/System/Library/Frameworks/UIKit.framework/UIKit",
    aliases: &["/UIKit-alias"],
    class_exports: &[&[("UIView", 1), ("UISlider", 2)]],
    function_exports: &[&[("_UIApplicationMain", 3)]],
    constant_exports: &[&[("_UIKeyboardDidShowNotification", 4)]],
};
static CG: HostDylib = HostDylib {
    path: "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics",
    aliases: &[], class_exports: &[], constant_exports: &[],
    function_exports: &[&[("_CGContextDrawImage", 5)]],
};
static DYLIB_LIST: &[&HostDylib] = &[&UI, &CG];

fn search_lists<T>(lists: &'static [&'static [(&'static str, T)]], symbol: &str)
    -> Option<&'static (&'static str, T)>
{
    lists.iter().find_map(|list| list.iter().find(|(name, _)| *name == symbol))
}

#[path = "../../../runtime/src/dyld/original_providers.rs"]
mod original_providers;
#[path = "../../../runtime/src/mach_o/cached_images/manifest.rs"]
mod manifest;
#[path = "../../../runtime/src/objc/oldnewios_signature/encoding.rs"]
pub mod encoding;
mod objc { pub mod oldnewios_signature { pub use crate::encoding; } }
#[path = "../../../runtime/src/frameworks/original_ui/contracts.rs"]
mod input_contracts;

#[cfg(test)]
mod tests {
    use super::*;
    use original_providers::OriginalProviders;

    #[test]
    fn original_image_removes_the_whole_host_framework_surface() {
        let original = OriginalProviders::from_images([UI.path]);
        assert!(original.search(|d| d.class_exports, "UIView").is_none());
        assert!(original.search(|d| d.class_exports, "UISlider").is_none());
        assert!(original.search(|d| d.function_exports, "_UIApplicationMain").is_none());
        assert!(original.search(|d| d.constant_exports, "_UIKeyboardDidShowNotification").is_none());
    }

    #[test]
    fn framework_aliases_cannot_reenable_a_second_provider() {
        let original = OriginalProviders::from_images(["/UIKit-alias"]);
        assert!(original.owns(&UI));
        assert!(original.search(|d| d.class_exports, "UIView").is_none());
    }

    #[test]
    fn lower_api_bridges_remain_available() {
        let original = OriginalProviders::from_images([UI.path]);
        assert_eq!(original.search(|d| d.function_exports, "_CGContextDrawImage").unwrap().1, 5);
    }

    #[test]
    fn provider_choices_are_local_to_the_environment() {
        let original = OriginalProviders::from_images([UI.path]);
        let independent = OriginalProviders::default();
        assert!(original.search(|d| d.class_exports, "UIView").is_none());
        assert_eq!(independent.search(|d| d.class_exports, "UIView").unwrap().1, 1);
    }

    fn images(values: &[&str]) -> std::collections::HashSet<String> {
        values.iter().map(|value| (*value).to_owned()).collect()
    }

    #[test]
    fn old_app_pack_cannot_mask_required_shared_original_images() {
        let choices = [images(&["PrivateUI"]), images(&["PrivateUI", "UIKit"])];
        assert_eq!(manifest::choose(choices.iter(), &images(&["UIKit"])), Some(1));
        assert_eq!(manifest::choose(choices.iter(), &images(&[])), Some(0));
    }

    #[test]
    fn caches_with_partial_image_sets_are_never_combined() {
        let choices = [images(&["UIKit"]), images(&["CoreUI"])];
        assert_eq!(manifest::choose(choices.iter(), &images(&["UIKit", "CoreUI"])), None);
    }

    #[test]
    fn malformed_required_image_lists_are_not_treated_as_optional() {
        let malformed = plist::Value::Dictionary(plist::Dictionary::from_iter([
            ("RequiredOriginalImages", plist::Value::String("UIKit".into())),
        ]));
        assert!(manifest::paths(&malformed, "RequiredOriginalImages", false).is_err());
        let empty = plist::Value::Dictionary(plist::Dictionary::new());
        assert!(manifest::paths(&empty, "RequiredOriginalImages", false).unwrap().is_empty());
        assert!(manifest::paths(&empty, "Images", true).is_err());
    }

    #[test]
    fn original_input_abi_ignores_compiler_offsets_but_keeps_real_types() {
        assert!(input_contracts::compatible("v20@0:4{CGPoint=ff}8c16", "v@:{CGPoint=ff}c").unwrap());
        assert!(input_contracts::compatible("v16@0:4d8", "v@:d").unwrap());
        assert!(!input_contracts::compatible("v12@0:4f8", "v@:d").unwrap());
        assert!(!input_contracts::compatible("{CGPoint=dd}8@0:4", "{CGPoint=ff}@:").unwrap());
        assert!(!input_contracts::compatible("v16@0:4[2I]8", "v@:[3I]").unwrap());
    }

    #[test]
    fn original_input_abi_accepts_object_annotations_and_bool_spelling_only() {
        assert!(input_contracts::compatible("v16@0:4@\"UIView\"8B12", "v@:@c").unwrap());
        assert!(!input_contracts::compatible("v12@0:4I8", "v@:f").unwrap());
        assert!(!input_contracts::compatible("v12@0:4^v8", "v@:@").unwrap());
    }
}
