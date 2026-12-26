// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef ONFW_ANDARIUM_RUNTIME_H
#define ONFW_ANDARIUM_RUNTIME_H

#import "GuestRuntimeBackend.h"

NS_ASSUME_NONNULL_BEGIN

// App-local Android substrate for native validation. The caller mounts its
// display and controls the session on the main queue. This takes no firmware,
// external frameworks or APKs and does not participate in Apple boot admission.
FOUNDATION_EXPORT id<ONFGuestRuntimeBackend> _Nullable
ONFMakeEmbeddedAndariumRuntimeForValidation(NSError * _Nullable * _Nullable error);

NS_ASSUME_NONNULL_END
#endif
