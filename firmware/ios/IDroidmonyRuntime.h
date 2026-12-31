// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef ONFW_IDROIDMONTY_RUNTIME_H
#define ONFW_IDROIDMONTY_RUNTIME_H

#import "KernariumLinuxRuntime.h"

NS_ASSUME_NONNULL_BEGIN

// Creates the opt-in iDroidmony ARM64 JIT backend for an already validated
// format-4 image-boot package. The legacy Kernarium backend remains the
// default when the package does not declare linuxRuntime=idroidmony-jit.
FOUNDATION_EXPORT id<ONFGuestRuntimeBackend> _Nullable
ONFMakeIDroidmonyRuntime(
    ONFKernariumLinuxRuntimeConfiguration configuration,
    NSError * _Nullable * _Nullable error);

NS_ASSUME_NONNULL_END
#endif
