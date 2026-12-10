/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Declared private media notification names, shared by every importing client.
//! These are data exports, not substitute classes or implemented UI/services.
use crate::dyld::{ConstantExports, HostConstant, HostDylib};

macro_rules! notifications {
    ($($name:literal),* $(,)?) => { &[$(
        (concat!("_", $name), HostConstant::NSString($name)),
    )*] };
}
const FUSE_UI_NOTIFICATIONS: ConstantExports = notifications![
    "MusicClientDidLoadNotification",
    "MusicEntityProviderDidInvalidateNotification",
    "MusicUserInterfaceDidFinishLoadingStoreBagOnceNotification",
    "MusicUserInterfaceStoreFrontIDDidChangeNotification",
    "MusicUserInterfaceSupportedTabIdentifiersDidChangeNotification",
];
pub const FUSE_UI: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/FuseUI.framework/FuseUI",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[FUSE_UI_NOTIFICATIONS],
    function_exports: &[],
};
const STORE_SERVICES_NOTIFICATIONS: ConstantExports = notifications![
    "SSAccountStoreChangedNotification",
    "SSVNetworkingDidStartNotification",
    "SSVNetworkingDidStopNotification",
];
pub const STORE_SERVICES: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/StoreServices.framework/StoreServices",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[STORE_SERVICES_NOTIFICATIONS],
    function_exports: &[],
};
const ITUNES_STORE_NOTIFICATIONS: ConstantExports =
    notifications!["ISNetworkTypeChangedNotification"];
pub const ITUNES_STORE: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/iTunesStore.framework/iTunesStore",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[ITUNES_STORE_NOTIFICATIONS],
    function_exports: &[],
};
const RADIO_UI_NOTIFICATIONS: ConstantExports =
    notifications!["RURadioQueueFeederExplicitTracksEnabledDidChangeNotification"];
pub const RADIO_UI: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/RadioUI.framework/RadioUI",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[RADIO_UI_NOTIFICATIONS],
    function_exports: &[],
};
const STORE_KIT_UI_NOTIFICATIONS: ConstantExports = notifications![
    "SKUIApplicationPageDidUpdateNotification",
    "SKUIApplicationPageDidDisplayNotification"
];
pub const STORE_KIT_UI: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/StoreKitUI.framework/StoreKitUI",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[STORE_KIT_UI_NOTIFICATIONS],
    function_exports: &[],
};
pub const MEDIA_PLAYER_NOTIFICATIONS: ConstantExports = notifications![
    "MPCloudServiceStatusControllerCloudLibraryEnabledDidChangeNotification",
    "MPCloudServiceStatusControllerSubscriptionStatusDidChangeNotification",
    "MPAVControllerDidReloadWithPlaybackContextNotification",
    "MPAVControllerWillReloadWithPlaybackContextNotification",
    "MPAVControllerContentsChangedNotification",
    "MPAVControllerItemChangedNotification",
    "MPAVControllerItemWillChangeNotification",
    "MPAVControllerPlaybackErrorNotification",
    "MPAVControllerRateDidChangeNotification",
    "MPPlayerPlaybackLeaseControllerDidPausePlaybackForLeaseEndNotification",
    "MPMediaLibraryAvailableMediaLibrariesDidChangeNotification",
];
