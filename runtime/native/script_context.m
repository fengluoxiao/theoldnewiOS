/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>
#import <JavaScriptCore/JavaScriptCore.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// Ordinary sandboxed JavaScriptCore: no JIT entitlement, executable-memory
// allocation or guest machine-code compilation. Native objects stay native.
void *oldnewios_script_context_create(void) {
    @autoreleasepool {
        JSContext *context = [JSContext new];
        context[@"console"] = @{@"log": ^(JSValue *value) { NSLog(@"[SCRIPT] %@", value); }};
        [context evaluateScript:@"var App = {};" withSourceURL:[NSURL URLWithString:@"oldnewios://application-lifecycle"]];
        return (__bridge_retained void *)context;
    }
}
void oldnewios_script_context_destroy(void *handle) {
    if (handle) { id value = CFBridgingRelease(handle); (void)value; }
}
char *oldnewios_script_context_evaluate(void *handle, const uint8_t *bytes, uint32_t length, const char *url, int32_t launch) {
    @autoreleasepool {
        @try {
            JSContext *context = (__bridge JSContext *)handle;
            if (!context) return strdup("JavaScript context unavailable");
            context.exception = nil;
            NSString *script = [[NSString alloc] initWithBytes:bytes length:length encoding:NSUTF8StringEncoding];
            if (!script) return strdup("Application script is not UTF-8");
            NSString *source = url ? [NSString stringWithUTF8String:url] : @"oldnewios://script";
            [context evaluateScript:script withSourceURL:[NSURL URLWithString:source]];
            if (!context.exception && launch) {
                [context evaluateScript:@"if (typeof App.onLaunch !== 'function') throw new Error('App.onLaunch is unavailable'); App.onLaunch({});"
                    withSourceURL:[NSURL URLWithString:@"oldnewios://application-launch"]];
            }
            if (context.exception) {
                NSString *message = [NSString stringWithFormat:@"%@\n%@", context.exception, context.exception[@"stack"]];
                return strdup(message.UTF8String ?: "JavaScript exception");
            }
            return NULL;
        } @catch (NSException *exception) {
            return strdup(exception.reason.UTF8String ?: "Native JavaScript exception");
        }
    }
}
void oldnewios_script_context_error_free(char *error) { free(error); }
