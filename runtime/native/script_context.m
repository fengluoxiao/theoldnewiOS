/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>
#import <JavaScriptCore/JavaScriptCore.h>
#import <UIKit/UIKit.h>
#import <MediaPlayer/MediaPlayer.h>
#import <StoreKit/StoreKit.h>
#import <SystemConfiguration/SystemConfiguration.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

@interface ONApplicationScript : NSObject
@property(nonatomic) JSContext *js;
@property(nonatomic) NSMutableDictionary *timers;
@property(nonatomic) NSDictionary *configuration;
@property(nonatomic) uint64_t nextTimer;
@property(nonatomic) BOOL closed;
@property(nonatomic) NSDictionary *eligibility;
@property(nonatomic) NSDictionary *bag;
@property(nonatomic) NSURLSession *session;
@property(nonatomic) NSMutableDictionary *requests;
@property(nonatomic) uint64_t documentRevision;
@property(nonatomic) BOOL hasDocumentRevision;
@property(nonatomic) NSMutableArray<NSHTTPCookie *> *cookies;
@property(nonatomic) NSMutableArray<NSData *> *metrics;
@end
@implementation ONApplicationScript
@end
#include "script_cookies.h"
#include "script_metrics.h"
extern void *oldnewios_media_query_copy(int32_t,int32_t,const uint8_t *,uint32_t,int32_t,uint32_t *);
extern void *oldnewios_media_player_copy(int32_t,uint32_t *);
extern void *oldnewios_media_item_property_copy(uint64_t,const char *,uint32_t *);
extern void oldnewios_media_bytes_free(void *);
extern int32_t oldnewios_media_player_command(int32_t,int32_t,double,const uint64_t *,uint32_t);
static id mediaResult(void *bytes,uint32_t length){
    if(!bytes)return nil;
    id value=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:bytes length:length] options:NSPropertyListMutableContainers format:NULL error:NULL];
    oldnewios_media_bytes_free(bytes);return value;
}
static id javascriptMediaIDs(id value){
    if([value isKindOfClass:NSDictionary.class]){NSMutableDictionary *r=[NSMutableDictionary new];for(NSString *key in value){id item=value[key];r[key]=[key hasSuffix:@"ID"]&&[item isKindOfClass:NSNumber.class]?[item stringValue]:javascriptMediaIDs(item);}return r;}
    if([value isKindOfClass:NSArray.class]){NSMutableArray *r=[NSMutableArray new];for(id item in value)[r addObject:javascriptMediaIDs(item)];return r;}return value;
}
static id plistValue(id value){
    if(!value||value==NSNull.null)return nil;
    if([value isKindOfClass:NSDictionary.class]){NSMutableDictionary *r=[NSMutableDictionary new];for(id key in value){id item=plistValue(value[key]);if(item)r[key]=item;}return r;}
    if([value isKindOfClass:NSArray.class]){NSMutableArray *r=[NSMutableArray new];for(id item in value){id v=plistValue(item);if(v)[r addObject:v];}return r;}return value;
}
// Ordinary sandboxed JavaScriptCore: no JIT entitlement or guest machine-code
// compilation. Only native values cross this internal host boundary.
void *oldnewios_script_context_create(void) {
    @autoreleasepool {
        ONApplicationScript *state=[ONApplicationScript new];state.js=[JSContext new];state.timers=[NSMutableDictionary new];state.requests=[NSMutableDictionary new];state.eligibility=@{@"isFinal":@NO};state.cookies=[NSMutableArray new];state.metrics=[NSMutableArray new];
        NSURLSessionConfiguration *sessionConfig=NSURLSessionConfiguration.ephemeralSessionConfiguration;sessionConfig.HTTPCookieStorage=nil;sessionConfig.URLCredentialStorage=nil;state.session=[NSURLSession sessionWithConfiguration:sessionConfig];
        JSContext *context=state.js;__weak ONApplicationScript *weakState=state;
        void(^log)(void)=^{NSMutableArray *parts=[NSMutableArray new];for(JSValue *v in JSContext.currentArguments)[parts addObject:v.toString?:@""];NSLog(@"[SCRIPT] %@",[parts componentsJoinedByString:@" "]);};
        context[@"console"]=@{@"log":log,@"info":log,@"error":log,@"warn":log,@"debug":log};
        NSMutableDictionary *native=[NSMutableDictionary new];
        native[@"recordEvent"]=^(JSValue *channel,JSValue *event){ONApplicationScript *s=weakState;if(s&&!s.closed)recordScriptMetric(s,channel,event);};
        native[@"flushEvents"]=^{ONApplicationScript *s=weakState;if(s)flushScriptMetrics(s);};
        native[@"cookieGet"]=^NSString *{ONApplicationScript *s=weakState;return s?scriptCookieString(s,nil):@"";};
        native[@"cookieSet"]=^(JSValue *value){ONApplicationScript *s=weakState;if(s&&!s.closed)setScriptCookie(s,value);};
        native[@"schedule"]=^NSNumber *(JSValue *callback,double milliseconds,BOOL repeats,JSValue *arguments){
            ONApplicationScript *s=weakState;if(!s||s.closed)return @0;
            NSNumber *token=@(++s.nextTimer);dispatch_source_t timer=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_main_queue());s.timers[token]=timer;
            double delay=isfinite(milliseconds)?fmax(milliseconds,0.0):0.0;delay=fmin(delay,2147483647.0);
            uint64_t interval=(uint64_t)(fmax(delay,1.0)*NSEC_PER_MSEC);
            dispatch_source_set_timer(timer,dispatch_time(DISPATCH_TIME_NOW,(int64_t)(delay*NSEC_PER_MSEC)),repeats?interval:DISPATCH_TIME_FOREVER,0);
            dispatch_source_set_event_handler(timer,^{ONApplicationScript *owner=weakState;if(!owner||owner.closed)return;
                if(!repeats){dispatch_source_t current=owner.timers[token];if(current)dispatch_source_cancel(current);[owner.timers removeObjectForKey:token];}
                [callback callWithArguments:arguments.toArray?:@[]];});dispatch_resume(timer);return token;
        };
        native[@"cancelTimer"]=^(NSNumber *token){ONApplicationScript *s=weakState;dispatch_source_t timer=s.timers[token];if(timer)dispatch_source_cancel(timer);[s.timers removeObjectForKey:token];};
        native[@"storageGet"]=^NSString *(NSString *key){ONApplicationScript *s=weakState;NSString *scope=s.configuration[@"storageNamespace"];if(!scope)return nil;return [NSUserDefaults.standardUserDefaults stringForKey:[NSString stringWithFormat:@"oldnewios.script.%@.%@",scope,key]];};
        native[@"storageSet"]=^(NSString *key,JSValue *value){ONApplicationScript *s=weakState;NSString *scope=s.configuration[@"storageNamespace"];if(!scope)return;NSString *name=[NSString stringWithFormat:@"oldnewios.script.%@.%@",scope,key];if(value.isNull||value.isUndefined)[NSUserDefaults.standardUserDefaults removeObjectForKey:name];else [NSUserDefaults.standardUserDefaults setObject:value.toString forKey:name];};
        native[@"mediaAuthorization"]=^NSNumber *{return @(MPMediaLibrary.authorizationStatus);};
        native[@"requestMediaAuthorization"]=^(JSValue *callback){[MPMediaLibrary requestAuthorization:^(MPMediaLibraryAuthorizationStatus status){dispatch_async(dispatch_get_main_queue(),^{ONApplicationScript *s=weakState;if(s&&!s.closed)[callback callWithArguments:@[@(status)]];});}];};
        native[@"mediaQuery"]=^id(int32_t kind,int32_t grouping,JSValue *predicates){
            NSArray *list=predicates.isArray?predicates.toArray:@[];
            NSData *data=[NSPropertyListSerialization dataWithPropertyList:list format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];uint32_t length=0;
            void *bytes=oldnewios_media_query_copy(kind,grouping,data.bytes,(uint32_t)data.length,kind==3?2:1,&length);return javascriptMediaIDs(mediaResult(bytes,length));
        };
        native[@"mediaPlayer"]=^id(int32_t kind){uint32_t length=0;void *bytes=oldnewios_media_player_copy(kind,&length);return javascriptMediaIDs(mediaResult(bytes,length));};
        native[@"mediaItemProperty"]=^id(NSString *identifier,NSString *property){
            const char *text=identifier.UTF8String;char *end=NULL;
            if(!text||!*text||strspn(text,"0123456789")!=strlen(text))return @{@"error":@"Invalid media identifier"};
            errno=0;uint64_t mediaID=strtoull(text,&end,10);if(errno||*end)return @{@"error":@"Invalid media identifier"};
            uint32_t length=0;void *bytes=oldnewios_media_item_property_copy(mediaID,property.UTF8String,&length);
            id result=mediaResult(bytes,length);
            if([property hasSuffix:@"ID"]&&[result[@"value"] isKindOfClass:NSNumber.class])return @{@"value":[result[@"value"] stringValue]};
            return javascriptMediaIDs(result);
        };
        native[@"mediaCommand"]=^NSNumber *(int32_t kind,int32_t command,double value,JSValue *identifiers){
            NSArray *values=identifiers.isArray?identifiers.toArray:@[];if(values.count>100000)return @(-4);
            uint64_t *ids=calloc(values.count?:1,sizeof(uint64_t));if(!ids)return @(-1);
            for(NSUInteger i=0;i<values.count;i++)ids[i]=[values[i] unsignedLongLongValue];
            int32_t result=oldnewios_media_player_command(kind,command,value,ids,(uint32_t)values.count);free(ids);return @(result);
        };
        native[@"serviceEligibility"]=^NSDictionary *{return weakState.eligibility;};
        native[@"requestServiceEligibility"]=^(JSValue *callback){
            SKCloudServiceController *service=[SKCloudServiceController new];
            [service requestCapabilitiesWithCompletionHandler:^(SKCloudServiceCapability capabilities,NSError *error){dispatch_async(dispatch_get_main_queue(),^{
                ONApplicationScript *s=weakState;if(!s||s.closed)return;
                if(error){[callback callWithArguments:@[@0,@{@"isFinal":@YES,@"error":error.localizedDescription?:@"Service eligibility unavailable"}]];return;}
                BOOL playable=(capabilities&SKCloudServiceCapabilityMusicCatalogPlayback)!=0;
                s.eligibility=@{@"subscribed":@(playable),@"isFinal":@YES};
                [callback callWithArguments:@[@(playable?1:0),s.eligibility]];
            });}];
        };
        native[@"openAppSettings"]=^{[UIApplication.sharedApplication openURL:[NSURL URLWithString:UIApplicationOpenSettingsURLString] options:@{} completionHandler:nil];};
        native[@"getBag"]=^NSDictionary *{return weakState.bag;};
        native[@"playCatalog"]=^(NSDictionary *options,JSValue *callback){
            ONApplicationScript *s=weakState;
            if(!s||s.closed||![s.configuration[@"networkAccess"] boolValue]){[callback callWithArguments:@[@NO]];return;}
            @try{
                NSMutableArray<NSString *> *ids=[NSMutableArray new];
                for(NSDictionary *entry in options[@"items"]){id identifier=entry[@"id"]?:entry[@"metadata"][@"id"];if([identifier isKindOfClass:NSString.class]||[identifier isKindOfClass:NSNumber.class])[ids addObject:[identifier description]];}
                if(!ids.count){[callback callWithArguments:@[@NO]];return;}
                MPMusicPlayerController *p=MPMusicPlayerController.systemMusicPlayer;
                MPMusicPlayerStoreQueueDescriptor *queue=[[MPMusicPlayerStoreQueueDescriptor alloc]initWithStoreIDs:ids];
                NSNumber *index=options[@"selectedTrackIndex"];if(index&&index.unsignedIntegerValue<ids.count)queue.startItemID=ids[index.unsignedIntegerValue];
                [p setQueueWithDescriptor:queue];
                if(options[@"shuffle"])p.shuffleMode=[options[@"shuffle"] boolValue]?MPMusicShuffleModeSongs:MPMusicShuffleModeOff;
                [p prepareToPlayWithCompletionHandler:^(NSError *error){dispatch_async(dispatch_get_main_queue(),^{
                    ONApplicationScript *owner=weakState;if(!owner||owner.closed)return;
                    if(error){NSLog(@"[MEDIA-CATALOG] %@",error.localizedDescription);[callback callWithArguments:@[@NO]];return;}
                    [p play];double deadline=NSProcessInfo.processInfo.systemUptime+5.0;
                    __block void(^confirm)(void);
                    confirm=^{ONApplicationScript *current=weakState;if(!current||current.closed){confirm=nil;return;}
                        if(p.playbackState==MPMusicPlaybackStatePlaying&&p.nowPlayingItem){[callback callWithArguments:@[@YES]];confirm=nil;}
                        else if(NSProcessInfo.processInfo.systemUptime>=deadline){[callback callWithArguments:@[@NO]];confirm=nil;}
                        else dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC/10),dispatch_get_main_queue(),confirm);
                    };confirm();
                });}];
            }@catch(NSException *e){NSLog(@"[MEDIA-CATALOG] %@",e.reason);[callback callWithArguments:@[@NO]];}
        };
        native[@"formatNumber"]=^NSString *(double number){NSNumberFormatter *f=[NSNumberFormatter new];f.numberStyle=NSNumberFormatterDecimalStyle;return [f stringFromNumber:@(number)];};
        native[@"formatDate"]=^NSString *(JSValue *date,NSString *skeleton){NSDate *value=date.toDate;if(!value)return @"";NSDateFormatter *f=[NSDateFormatter new];f.dateFormat=[NSDateFormatter dateFormatFromTemplate:skeleton options:0 locale:NSLocale.currentLocale];return [f stringFromDate:value];};
        native[@"request"]=^NSNumber *(NSDictionary *options,JSValue *callback){
            ONApplicationScript *s=weakState;if(!s||s.closed)return @0;
            NSNumber *token=@(++s.nextTimer);NSURL *url=[NSURL URLWithString:options[@"url"]?:@""];
            if(![s.configuration[@"networkAccess"] boolValue]||!url||![@[@"http",@"https"] containsObject:url.scheme.lowercaseString]){
                dispatch_async(dispatch_get_main_queue(),^{ONApplicationScript *owner=weakState;if(owner&&!owner.closed)[callback callWithArguments:@[@{@"status":@0,@"body":@"",@"error":@"Network access is disabled or the URL is unsupported"}]];});return token;
            }
            NSMutableURLRequest *request=[NSMutableURLRequest requestWithURL:url];request.HTTPMethod=options[@"method"]?:@"GET";
            NSDictionary *headers=options[@"headers"];for(NSString *name in headers)[request setValue:[headers[name] description] forHTTPHeaderField:name];
            if(![request valueForHTTPHeaderField:@"Cookie"]){NSString *cookie=scriptCookieString(s,url);if(cookie.length)[request setValue:cookie forHTTPHeaderField:@"Cookie"];}
            if([options[@"body"] isKindOfClass:NSString.class])request.HTTPBody=[options[@"body"] dataUsingEncoding:NSUTF8StringEncoding];
            double timeout=[options[@"timeout"] doubleValue];if(timeout>0)request.timeoutInterval=timeout/1000.0;
            NSURLSessionDataTask *task=[s.session dataTaskWithRequest:request completionHandler:^(NSData *data,NSURLResponse *response,NSError *error){dispatch_async(dispatch_get_main_queue(),^{
                ONApplicationScript *owner=weakState;if(!owner||owner.closed||!owner.requests[token])return;[owner.requests removeObjectForKey:token];
                NSHTTPURLResponse *http=[response isKindOfClass:NSHTTPURLResponse.class]?(NSHTTPURLResponse *)response:nil;
                if(http)storeScriptCookies(owner,[NSHTTPCookie cookiesWithResponseHeaderFields:http.allHeaderFields forURL:http.URL]);
                NSString *body=[[NSString alloc]initWithData:data?:[NSData data] encoding:NSUTF8StringEncoding];
                if(!body)body=[[NSString alloc]initWithData:data encoding:NSISOLatin1StringEncoding];
                NSMutableDictionary *result=[@{@"status":@(http?http.statusCode:0),@"body":body?:@"",@"headers":http.allHeaderFields?:@{}} mutableCopy];
                if(error)result[@"error"]=error.localizedDescription;[callback callWithArguments:@[result]];
            });}];s.requests[token]=task;[task resume];return token;
        };
        native[@"abortRequest"]=^(NSNumber *token){ONApplicationScript *s=weakState;NSURLSessionTask *task=s.requests[token];[task cancel];[s.requests removeObjectForKey:token];};
        context[@"ONNative"]=native;
        [context evaluateScript:@"var App = {};" withSourceURL:[NSURL URLWithString:@"oldnewios://application-lifecycle"]];
        return (__bridge_retained void *)state;
    }
}
void oldnewios_script_context_destroy(void *handle) {
    if(handle){
        // Rust destruction can originate on a guest coroutine stack. Invalidate
        // callbacks immediately, then release every JSValue/VM on the real
        // main run loop, just like asynchronous native framework callbacks.
        ONApplicationScript *s=CFBridgingRelease(handle);s.closed=YES;
        dispatch_async(dispatch_get_main_queue(), ^{
            flushScriptMetrics(s);
            for(id key in s.timers)dispatch_source_cancel(s.timers[key]);
            [s.timers removeAllObjects];[s.session invalidateAndCancel];
            [s.requests removeAllObjects];s.js=nil;
        });
    }
}
void oldnewios_script_context_configure(void *handle,const uint8_t *bytes,uint32_t length){
    ONApplicationScript *s=(__bridge ONApplicationScript *)handle;
    id config=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:bytes length:length] options:0 format:NULL error:NULL];
    s.configuration=[config isKindOfClass:NSDictionary.class]?config:@{};
    restoreScriptCookies(s);
    UIDevice *device=UIDevice.currentDevice;UIScreen *screen=UIScreen.mainScreen;
    NSMutableDictionary *merged=[s.configuration mutableCopy];
    NSMutableDictionary *deviceInfo=[@{@"systemVersion":device.systemVersion,@"pixelRatio":@(screen.scale),@"model":device.model} mutableCopy];
    if(s.configuration[@"storageNamespace"])deviceInfo[@"appIdentifier"]=s.configuration[@"storageNamespace"];
    if(s.configuration[@"appVersion"])deviceInfo[@"appVersion"]=s.configuration[@"appVersion"];
    if(device.identifierForVendor)deviceInfo[@"guid"]=device.identifierForVendor.UUIDString;
    merged[@"device"]=deviceInfo;
    NSDictionary *dataCapacity=[NSFileManager.defaultManager attributesOfFileSystemForPath:NSHomeDirectory() error:NULL];
    NSDictionary *systemCapacity=[NSFileManager.defaultManager attributesOfFileSystemForPath:@"/" error:NULL];
    NSMutableDictionary *capacities=[NSMutableDictionary new];
    if(dataCapacity[NSFileSystemSize])capacities[@"totalDataCapacity"]=dataCapacity[NSFileSystemSize];
    if(dataCapacity[NSFileSystemFreeSize])capacities[@"totalDataAvailable"]=dataCapacity[NSFileSystemFreeSize];
    if(systemCapacity[NSFileSystemSize]){capacities[@"totalSystemCapacity"]=systemCapacity[NSFileSystemSize];capacities[@"totalDiskCapacity"]=systemCapacity[NSFileSystemSize];}
    if(systemCapacity[NSFileSystemFreeSize])capacities[@"totalSystemAvailable"]=systemCapacity[NSFileSystemFreeSize];
    merged[@"deviceCapacities"]=capacities;
    NSMutableDictionary *settings=[merged[@"settings"] mutableCopy]?:[NSMutableDictionary new];if(!settings[@"language"])settings[@"language"]=NSLocale.preferredLanguages.firstObject?:@"en";merged[@"settings"]=settings;
    NSString *network=@"";
    if([merged[@"networkAccess"] boolValue]){SCNetworkReachabilityRef reach=SCNetworkReachabilityCreateWithName(NULL,"init.itunes.apple.com");SCNetworkReachabilityFlags flags=0;if(reach){if(SCNetworkReachabilityGetFlags(reach,&flags)&&(flags&kSCNetworkReachabilityFlagsReachable)&&!(flags&kSCNetworkReachabilityFlagsConnectionRequired))network=(flags&kSCNetworkReachabilityFlagsIsWWAN)?@"cellular":@"wifi";CFRelease(reach);}}
    merged[@"networkConnectionType"]=network;
    s.js[@"ONConfiguration"]=merged;
    [s.js evaluateScript:@"__ONConfigureResources(ONConfiguration);" withSourceURL:[NSURL URLWithString:@"oldnewios://resource-configuration"]];
    if([merged[@"networkAccess"] boolValue]){
        __weak ONApplicationScript *weak=s;
        NSURLSessionDataTask *task=[s.session dataTaskWithURL:[NSURL URLWithString:@"https://init.itunes.apple.com/bag.xml"] completionHandler:^(NSData *data,NSURLResponse *response,NSError *error){
            if(error||!data)return;
            id value=[NSPropertyListSerialization propertyListWithData:data options:0 format:NULL error:NULL];
            if([value isKindOfClass:NSDictionary.class]&&[value[@"bag"] isKindOfClass:NSData.class])value=[NSPropertyListSerialization propertyListWithData:value[@"bag"] options:0 format:NULL error:NULL];
            if(![value isKindOfClass:NSDictionary.class])return;
            dispatch_async(dispatch_get_main_queue(),^{ONApplicationScript *owner=weak;if(!owner||owner.closed)return;owner.bag=value;JSValue *callback=owner.js[@"itms"][@"onBagChange"];if(!callback.isUndefined&&!callback.isNull)[callback callWithArguments:@[]];});
        }];[task resume];
    }
}
void *oldnewios_script_context_document_copy(void *handle,uint32_t *length){
    @autoreleasepool{@try{
        ONApplicationScript *s=(__bridge ONApplicationScript *)handle;JSContext *context=s.js;id snapshot;
        if(context.exception){snapshot=@{@"error":context.exception.toString?:@"Script error"};context.exception=nil;}
        else {
            uint64_t revision=(uint64_t)[context[@"__ONDocumentRevision"] callWithArguments:@[]].toDouble;
            if(s.hasDocumentRevision&&s.documentRevision==revision){*length=0;return NULL;}
            snapshot=plistValue([context[@"__ONDocumentSnapshot"] callWithArguments:@[]].toDictionary);
            s.documentRevision=revision;s.hasDocumentRevision=YES;
        }
        NSData *data=[NSPropertyListSerialization dataWithPropertyList:snapshot?:@{} format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        if(!data){*length=0;return NULL;}void *out=malloc(data.length);if(!out){*length=0;return NULL;}memcpy(out,data.bytes,data.length);*length=(uint32_t)data.length;return out;
    }@catch(NSException *e){*length=0;return NULL;}}
}
void oldnewios_script_context_viewport(void *handle,double width,double height){ONApplicationScript *s=(__bridge ONApplicationScript *)handle;[s.js[@"__ONSetViewport"] callWithArguments:@[@(width),@(height)]];}
void oldnewios_script_context_document_event(void *handle,uint32_t node,const char *type,const uint8_t *text,uint32_t length){
    ONApplicationScript *s=(__bridge ONApplicationScript *)handle;
    NSString *value=text?[[NSString alloc]initWithBytes:text length:length encoding:NSUTF8StringEncoding]:nil;
    [s.js[@"__ONDispatchDocumentEvent"] callWithArguments:@[@(node),[NSString stringWithUTF8String:type],value?@{@"value":value}:@{}]];
}
void oldnewios_script_context_bytes_free(void *bytes){free(bytes);}
char *oldnewios_script_context_evaluate(void *handle, const uint8_t *bytes, uint32_t length, const char *url, int32_t launch) {
    @autoreleasepool {
        @try {
            ONApplicationScript *state = (__bridge ONApplicationScript *)handle;JSContext *context=state.js;
            if (!context) return strdup("JavaScript context unavailable");
            context.exception = nil;
            NSString *script = [[NSString alloc] initWithBytes:bytes length:length encoding:NSUTF8StringEncoding];
            if (!script) return strdup("Application script is not UTF-8");
            NSString *source = url ? [NSString stringWithUTF8String:url] : @"oldnewios://script";
            [context evaluateScript:script withSourceURL:[NSURL URLWithString:source]];
            if (!context.exception && launch) {
                [context evaluateScript:@"if (typeof App.onLaunch !== 'function') throw new Error('App.onLaunch is unavailable'); App.onLaunch(globalThis.ONConfiguration && ONConfiguration.launchOptions || {});"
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
