// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef ONFW_KERNARIUM_LINUX_RUNTIME_H
#define ONFW_KERNARIUM_LINUX_RUNTIME_H

#import "GuestRuntimeBackend.h"

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSUInteger, ONFKernariumLinuxProvisioningPhase) {
    ONFKernariumLinuxProvisioningPhaseWaitingForGuest = 0,
    ONFKernariumLinuxProvisioningPhaseVerifying,
    ONFKernariumLinuxProvisioningPhaseTransferring,
    ONFKernariumLinuxProvisioningPhasePreparing,
    ONFKernariumLinuxProvisioningPhaseAlreadyPrepared,
    ONFKernariumLinuxProvisioningPhasePrepared,
    ONFKernariumLinuxProvisioningPhaseFailed,
    ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs,
};

typedef void (^ONFKernariumLinuxCacheRepairInputsCompletion)(
    NSArray<NSDictionary *> * _Nullable inputs,
    NSError * _Nullable error);

@protocol ONFKernariumLinuxProvisioningObserver <NSObject>
// Implementations receive this callback on the main queue.
- (void)kernariumLinuxProvisioningPhase:(ONFKernariumLinuxProvisioningPhase)phase
                                 message:(NSString *)message
                                    done:(uint64_t)done
                                   total:(uint64_t)total;
- (void)kernariumLinuxCacheRepairInputsRequired:
    (ONFKernariumLinuxCacheRepairInputsCompletion)completion;
@end

typedef NS_ENUM(NSUInteger, ONFKernariumLinuxBootShape) {
    // Legacy external format-4 package: readonly ext4 rootfs + disposable
    // writable ext4 overlay, formatted by Kernarium at each launch.
    ONFKernariumLinuxBootShapeLegacyOverlay = 0,
    // Compact format-4 package (runtime API 65): readonly EROFS image +
    // framework-managed persistent sparse GPT data disk.
    ONFKernariumLinuxBootShapeImageDisk = 1,
};

// Boots the generic Kernarium Linux guest. For LegacyOverlay, `rootfsURL`
// and `overlayURL` must be existing regular files and paths must be
// representable in a UBD kernel argument (no whitespace, quotes, commas,
// colons, or byte 0xA0). For ImageDisk, `imageURL` must be an existing
// readable regular EROFS image, `imageInitPath` must be null or an absolute
// printable-ASCII path inside the image, and `dataDiskURL` names a persistent
// regular file (or an absent path whose parent directory is writable).
// Kernarium creates that sparse GPT data disk when absent and never formats
// or shrinks an existing one. `dataDiskGiB` is 16...2048 when nonzero;
// `dataLayout` is 2 for the compact package. Neither shape accepts Android
// arguments or an IPSW.
typedef struct ONFKernariumLinuxRuntimeConfiguration {
    ONFKernariumLinuxBootShape bootShape;
    __unsafe_unretained NSURL *rootfsURL;
    __unsafe_unretained NSURL *overlayURL;
    __unsafe_unretained NSURL *imageURL;
    __unsafe_unretained NSString * _Nullable imageInitPath;
    __unsafe_unretained NSURL *dataDiskURL;
    uint32_t dataDiskGiB;
    uint32_t dataLayout;
    // Optional iDroidmony guest inputs. The Kernarium runtime ignores these
    // fields; the explicit iDroidmony backend requires both URLs.
    __unsafe_unretained NSURL * _Nullable kernelURL;
    __unsafe_unretained NSURL * _Nullable initrdURL;
    // Exactly three verified Apple input dictionaries from
    // ONFKernariumLinuxVerifyStagedTargets, in DeviceTree -> SystemOS -> OS
    // order. A repeat image boot may instead leave this nil or empty when
    // ONFKernariumLinuxDataDiskIsPrepared proves the persistent data disk
    // already completed first-time preparation. Legacy overlay boot must
    // leave this nil.
    __unsafe_unretained NSArray<NSDictionary *> * _Nullable appleInputs;
    __unsafe_unretained id<ONFKernariumLinuxProvisioningObserver> _Nullable
        provisioningObserver;
    uint32_t guestMemoryMiB;
    uint32_t guestProcessorCount;
    uint32_t displayWidth;
    uint32_t displayHeight;
    uint32_t dotsPerInch;
    uint32_t enableIDroidmonyHostVulkan;
    // Set only when the package manifest carries a strict guest-side vGPU
    // inventory and a successful device compute probe receipt. Host Metal
    // availability alone is not sufficient to turn on the iDroid renderer.
    uint32_t idroidmonyGuestGPUPayloadVerified;
} ONFKernariumLinuxRuntimeConfiguration;

typedef struct ONFKernariumLinuxMemorySnapshot {
    uint32_t available;
    uint32_t requested_guest_mib;
    uint32_t guest_memory_admitted;
    uint32_t guest_memory_ceiling_mib;
    uint32_t increased_memory_limit;
    uint32_t extended_virtual_addressing;
    uint32_t runtime_running;
    uint32_t live_statistics_available;
    uint32_t gpu_plan_short_of_floor;
    uint64_t physical_memory_bytes;
    uint64_t process_limit_bytes;
    uint64_t gpu_plan_bytes;
    uint64_t gpu_plan_available_bytes;
    uint64_t gpu_plan_guest_bytes;
    uint64_t gpu_plan_engine_bytes;
    uint64_t gpu_plan_application_bytes;
    uint64_t gpu_plan_headroom_bytes;
    uint64_t guest_memory_bytes;
    uint64_t guest_memory_held_bytes;
    uint64_t gpu_memory_budget_bytes;
    uint64_t gpu_memory_used_bytes;
    uint64_t gpu_memory_refusals;
} ONFKernariumLinuxMemorySnapshot;

// Persistent data-disk boot receipt helpers. They live in the app's Library
// directory and bind to the GPT disk GUID, or to a reserved-area key persisted
// on a raw kernarium-data ext4 disk, plus the expected sparse size; they are
// not package files and never replace the guest's own prepared marker.
#ifdef __cplusplus
extern "C" {
#endif

FOUNDATION_EXPORT BOOL
ONFKernariumLinuxDataDiskIsPrepared(NSURL *dataDiskURL, uint32_t dataGiB);

FOUNDATION_EXPORT BOOL
ONFKernariumLinuxDataDiskMarkPrepared(NSURL *dataDiskURL, uint32_t dataGiB);

FOUNDATION_EXPORT id<ONFGuestRuntimeBackend> _Nullable
ONFMakeKernariumLinuxRuntime(
    ONFKernariumLinuxRuntimeConfiguration configuration,
    NSError * _Nullable * _Nullable error);

FOUNDATION_EXPORT BOOL
ONFKernariumLinuxReadMemorySnapshot(ONFKernariumLinuxMemorySnapshot *snapshot);

// Reports whether the selected Kernarium runtime has executable JIT memory
// prepared for the next Linux guest with this exact memory/vCPU shape.
FOUNDATION_EXPORT BOOL
ONFKernariumLinuxJITMatchesPrepared(uint32_t guestMemoryMiB,
                                    uint32_t guestProcessorCount);

#ifdef __cplusplus
}
#endif

NS_ASSUME_NONNULL_END
#endif
