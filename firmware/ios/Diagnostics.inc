// GPL-2.0-or-later. Durable host/engine logs, readable in LiveContainer.
static NSURL *DiagnosticDocuments(void) {
    return [NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
}
static NSURL *LaunchMarker(void) { return [DiagnosticDocuments() URLByAppendingPathComponent:@"Firmware-launch-in-progress.txt"]; }
static BOOL PreviousLaunchInterrupted;
static NSUncaughtExceptionHandler *PreviousExceptionHandler;
static void DiagnosticException(NSException *exception) {
    fprintf(stderr, "[HOST-EXCEPTION] %s: %s\n%s\n", exception.name.UTF8String,
            exception.reason.UTF8String, [exception.callStackSymbols componentsJoinedByString:@"\n"].UTF8String);
    fflush(stderr);
    if (PreviousExceptionHandler && PreviousExceptionHandler != DiagnosticException) PreviousExceptionHandler(exception);
}
static void DiagnosticsStart(void) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSURL *root = DiagnosticDocuments();
    [fm createDirectoryAtURL:root withIntermediateDirectories:YES attributes:nil error:nil];
    PreviousLaunchInterrupted = [fm fileExistsAtPath:LaunchMarker().path];
    NSURL *current = [root URLByAppendingPathComponent:@"Firmware-host.log"];
    NSURL *previous = [root URLByAppendingPathComponent:@"Firmware-host-previous.log"];
    if ([fm fileExistsAtPath:current.path]) {
        [fm removeItemAtURL:previous error:nil];
        [fm moveItemAtURL:current toURL:previous error:nil];
    }
    NSURL *linuxCurrent = [root URLByAppendingPathComponent:@"Firmware-linux-console.log"];
    NSURL *linuxPrevious = [root URLByAppendingPathComponent:@"Firmware-linux-console-previous.log"];
    if ([fm fileExistsAtPath:linuxCurrent.path]) {
        [fm removeItemAtURL:linuxPrevious error:nil];
        [fm moveItemAtURL:linuxCurrent toURL:linuxPrevious error:nil];
    }
    freopen(current.path.fileSystemRepresentation, "a", stdout);
    freopen(current.path.fileSystemRepresentation, "a", stderr);
    setvbuf(stdout, NULL, _IOLBF, 0); setvbuf(stderr, NULL, _IOLBF, 0);
    PreviousExceptionHandler = NSGetUncaughtExceptionHandler();
    NSSetUncaughtExceptionHandler(DiagnosticException);
    fprintf(stderr, "[HOST-START] iOS=%s previous-launch-incomplete=%d physical-memory=%llu\n",
            UIDevice.currentDevice.systemVersion.UTF8String, PreviousLaunchInterrupted,
            (unsigned long long)NSProcessInfo.processInfo.physicalMemory);
    NSURL *receiptURL = [NSBundle.mainBundle URLForResource:@"build" withExtension:@"json"];
    NSData *receiptData = receiptURL ? [NSData dataWithContentsOfURL:receiptURL] : nil;
    id receipt = receiptData ? [NSJSONSerialization JSONObjectWithData:receiptData options:0 error:nil] : nil;
    if ([receipt isKindOfClass:NSDictionary.class] && [receipt[@"source_commit"] isKindOfClass:NSString.class]) {
        fprintf(stderr, "[HOST-BUILD] source=%s\n", [receipt[@"source_commit"] UTF8String]);
    }
}
