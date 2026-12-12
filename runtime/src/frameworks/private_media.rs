/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Declared private media notification names, shared by every importing client.
//! These are data exports, not substitute classes or implemented UI/services.
use crate::dyld::{ConstantExports, HostConstant, HostDylib};
mod application_options;
mod store_services;
mod itunes_store;
mod url_bag;
mod network;
mod updatable_assets;
pub(crate) mod mpu_geometry;

pub const MPU_FOUNDATION: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/MPUFoundation.framework/MPUFoundation",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[],
    function_exports: &[mpu_geometry::FUNCTIONS],
};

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
    constant_exports: &[FUSE_UI_NOTIFICATIONS, FUSE_UI_VALUES],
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
    class_exports: &[store_services::CLASSES, updatable_assets::CLASSES],
    constant_exports: &[STORE_SERVICES_NOTIFICATIONS, STORE_SERVICES_VALUES],
    function_exports: &[store_services::FUNCTIONS],
};
const STORE_SERVICES_VALUES: ConstantExports = &[
    ("_SSVPlayActivityControllerEndpointIdentifierJingle", HostConstant::NSString("SSVPlayActivityControllerEndpointIdentifierJingle")),
    ("_SSVPlayActivityControllerEndpointIdentifierPairedDevice", HostConstant::NSString("SSVPlayActivityControllerEndpointIdentifierPairedDevice")),
];
const ITUNES_STORE_NOTIFICATIONS: ConstantExports =
    notifications!["ISNetworkTypeChangedNotification"];
pub const ITUNES_STORE: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/iTunesStore.framework/iTunesStore",
    aliases: &[],
    class_exports: &[itunes_store::CLASSES, url_bag::CLASSES, network::CLASSES],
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
    class_exports: &[application_options::CLASSES],
    constant_exports: &[STORE_KIT_UI_NOTIFICATIONS, STORE_KIT_UI_VALUES],
    function_exports: &[],
};
pub const MEDIA_PLAYER_NOTIFICATIONS: ConstantExports = notifications![
    "MPCloudServiceStatusControllerSubscriptionAvailabilityDidChangeNotification",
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

// Verified literal values from the ARMv7 13F69 reference. Its Music executable
// is byte-identical to the original IPA. These are shared framework contracts.
const FUSE_UI_VALUES: ConstantExports = &[
    (
        "_MusicClientContextSubscriptionRequiredOptionSourceType",
        HostConstant::NSString("sourceType"),
    ),
    (
        "_MusicFeaturedRatioStationShortcutType",
        HostConstant::NSString("com.apple.Music.featuredRadioStation"),
    ),
    (
        "_MusicNowPlayingPlayingShortcutType",
        HostConstant::NSString("com.apple.Music.nowPlaying"),
    ),
    (
        "_MusicSearchShortcutType",
        HostConstant::NSString("com.apple.Music.search"),
    ),
    (
        "_MusicTabIdentifierConnect",
        HostConstant::NSString("connect"),
    ),
    (
        "_MusicTabIdentifierForYou",
        HostConstant::NSString("for_you"),
    ),
    (
        "_MusicTabIdentifierLibrary",
        HostConstant::NSString("library"),
    ),
    (
        "_MusicTabIdentifierMyMusic",
        HostConstant::NSString("my_music"),
    ),
    ("_MusicTabIdentifierNew", HostConstant::NSString("new")),
    (
        "_MusicTabIdentifierPlaylists",
        HostConstant::NSString("playlists"),
    ),
    ("_MusicTabIdentifierRadio", HostConstant::NSString("radio")),
    (
        "_MusicURLShortcutIdentifierPurchasedPlaylist",
        HostConstant::NSString("purchased"),
    ),
];
const STORE_KIT_UI_VALUES: ConstantExports = &[
    (
        "_SKUILocalizedStringTableTabBar",
        HostConstant::NSString("TabBar"),
    ),
    (
        "_SKUIMediaSocialAdminPermissionsOptionIgnoreCache",
        HostConstant::NSString("SKUIMediaSocialAdminPermissionsOptionIgnoreCache"),
    ),
    (
        "_SKUIMediaSocialProfileOptionIgnoreCache",
        HostConstant::NSString("SKUIMediaSocialProfileOptionIgnoreCache"),
    ),
];
pub const MEDIA_PLAYER_VALUES: ConstantExports = &[
    (
        "_MPAVControllerErrorParameter",
        HostConstant::NSString("MPAVControllerErrorParameter"),
    ),
    (
        "_MPAVControllerItemParameter",
        HostConstant::NSString("MPAVControllerItemParameter"),
    ),
    (
        "_MPMediaItemPropertyAlbumArtistPersistentID",
        HostConstant::NSString("albumArtistPID"),
    ),
    (
        "_MPMediaItemPropertyAlbumPersistentID",
        HostConstant::NSString("albumPID"),
    ),
    (
        "_MPMediaItemPropertyArtistPersistentID",
        HostConstant::NSString("artistPID"),
    ),
    (
        "_MPMediaItemPropertyIsMusicVideo",
        HostConstant::NSString("isMusicVideo"),
    ),
    (
        "_MPMediaItemPropertyMediaType",
        HostConstant::NSString("mediaType"),
    ),
    (
        "_MPMediaItemPropertyStoreID",
        HostConstant::NSString("storeItemAdamID"),
    ),
    (
        "_MPMediaItemPropertyStorePlaylistID",
        HostConstant::NSString("storePlaylistAdamID"),
    ),
    (
        "_MPStoreAVItemErrorDomain",
        HostConstant::NSString("MPStoreAVItemErrorDomain"),
    ),
];
pub const AVFOUNDATION_VALUES: ConstantExports = &[
    (
        "_AVInitializeProtectedContentPlaybackSupportVideoKey",
        HostConstant::NSString("AVInitializeProtectedContentPlaybackSupportVideoKey"),
    ),
    (
        "_AVProtectedContentProviderFairPlay",
        HostConstant::NSString("AVProtectedContentProviderFairPlay"),
    ),
];
pub const CORE_FOUNDATION_VALUES: ConstantExports = &[
    (
        "_kCFUserNotificationAlertHeaderKey",
        HostConstant::NSString("AlertHeader"),
    ),
    (
        "_kCFUserNotificationAlertMessageKey",
        HostConstant::NSString("AlertMessage"),
    ),
    (
        "_kCFUserNotificationAlternateButtonTitleKey",
        HostConstant::NSString("AlternateButtonTitle"),
    ),
    (
        "_kCFUserNotificationDefaultButtonTitleKey",
        HostConstant::NSString("DefaultButtonTitle"),
    ),
    (
        "_kCFUserNotificationOtherButtonTitleKey",
        HostConstant::NSString("OtherButtonTitle"),
    ),
];
pub const UIKIT_VALUES: ConstantExports = &[(
    "_UIApplicationStateRestorationSystemVersionKey",
    HostConstant::NSString("UIApplicationStateRestorationSystemVersion"),
)];
