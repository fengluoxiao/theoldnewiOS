/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>
#import <StoreKit/StoreKit.h>
#import <SystemConfiguration/SystemConfiguration.h>
#import <CoreTelephony/CTTelephonyNetworkInfo.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

uint32_t oldnewios_network_route_flags(void) {
    struct sockaddr_in address={0};address.sin_len=sizeof(address);address.sin_family=AF_INET;
    SCNetworkReachabilityRef route=SCNetworkReachabilityCreateWithAddress(NULL,(const struct sockaddr *)&address);
    SCNetworkReachabilityFlags flags=0;
    if(route){if(!SCNetworkReachabilityGetFlags(route,&flags))flags=0;CFRelease(route);}
    return (uint32_t)flags;
}

// Legacy StoreServices describes bandwidth classes, not a modern radio ID.
// Keep newer cellular technologies in its existing broadband cellular class.
int32_t oldnewios_cellular_network_class(void) {
    @autoreleasepool {
        static CTTelephonyNetworkInfo *telephony;
        static dispatch_once_t once;
        dispatch_once(&once, ^{ telephony=[CTTelephonyNetworkInfo new]; });
        NSDictionary<NSString *,NSString *> *radios=telephony.serviceCurrentRadioAccessTechnology;
        NSString *service=telephony.dataServiceIdentifier;
        NSString *technology=service ? radios[service] : nil;
        if (!technology && radios.count==1) technology=radios.allValues.firstObject;
        if ([technology isEqualToString:CTRadioAccessTechnologyLTE] ||
            [technology isEqualToString:CTRadioAccessTechnologyNRNSA] ||
            [technology isEqualToString:CTRadioAccessTechnologyNR]) return 3;
        if ([technology isEqualToString:CTRadioAccessTechnologyWCDMA] ||
            [technology isEqualToString:CTRadioAccessTechnologyHSDPA] ||
            [technology isEqualToString:CTRadioAccessTechnologyHSUPA] ||
            [technology isEqualToString:CTRadioAccessTechnologyCDMAEVDORev0] ||
            [technology isEqualToString:CTRadioAccessTechnologyCDMAEVDORevA] ||
            [technology isEqualToString:CTRadioAccessTechnologyCDMAEVDORevB] ||
            [technology isEqualToString:CTRadioAccessTechnologyeHRPD]) return 2;
        // WWAN reachability still proves a cellular route when carrier details
        // are unavailable. Use the lowest cellular class, never "offline".
        return 1;
    }
}

char *oldnewios_url_transform(int32_t operation,const char *input,const char *base,int32_t directory) {
    @autoreleasepool {
        NSString *text=input ? [NSString stringWithUTF8String:input] : nil;
        NSURL *parent=base ? [NSURL URLWithString:[NSString stringWithUTF8String:base]] : nil;
        NSURL *result=nil;
        switch(operation) {
            case 0: if(text)result=[NSURL URLWithString:text relativeToURL:parent].absoluteURL;break;
            case 1: result=parent.URLByDeletingLastPathComponent;break;
            case 2: if(text)result=[parent URLByAppendingPathComponent:text isDirectory:directory!=0];break;
            case 4: if(text)result=[NSURL fileURLWithPath:text isDirectory:directory!=0];break;
        }
        const char *encoded=(operation==3 ? parent.path : result.absoluteString).UTF8String;
        return encoded ? strdup(encoded) : NULL;
    }
}

@interface ONHTTPResult : NSObject
@property(nonatomic) NSLock *lock;
@property(nonatomic) NSData *result;
@property(nonatomic) NSURLSessionDataTask *task;
@end
@implementation ONHTTPResult
@end

static NSData *encode(id value) {
    return [NSPropertyListSerialization dataWithPropertyList:value
        format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
}
static NSDictionary *failure(NSError *error) {
    return @{ @"errorDomain":error.domain ?: NSURLErrorDomain,
              @"errorCode":@(error.code),
              @"errorDescription":error.localizedDescription ?: @"Request failed." };
}
static void *copyBytes(NSData *data,uint32_t *length) {
    if(!data || data.length>UINT32_MAX) { *length=0;return NULL; }
    void *bytes=malloc(data.length ?: 1);
    if(!bytes) { *length=0;return NULL; }
    memcpy(bytes,data.bytes,data.length);*length=(uint32_t)data.length;return bytes;
}
void *oldnewios_http_session_create(void) {
    @autoreleasepool {
        // Ephemeral cookies/cache/credentials belong to this guest environment.
        NSURLSessionConfiguration *configuration=NSURLSessionConfiguration.ephemeralSessionConfiguration;
        return (__bridge_retained void *)[NSURLSession sessionWithConfiguration:configuration];
    }
}
void oldnewios_http_session_destroy(void *handle) {
    if(!handle)return;
    NSURLSession *session=(__bridge_transfer NSURLSession *)handle;
    [session invalidateAndCancel];
}
void *oldnewios_http_start(void *sessionHandle,const uint8_t *bytes,uint32_t length) {
    @autoreleasepool {
        NSDictionary *options=[NSPropertyListSerialization propertyListWithData:
            [NSData dataWithBytes:bytes length:length] options:0 format:NULL error:NULL];
        ONHTTPResult *state=[ONHTTPResult new];state.lock=[NSLock new];
        NSURL *url=[NSURL URLWithString:options[@"url"] ?: @""];
        if(!url || ![@[@"http",@"https"] containsObject:url.scheme.lowercaseString]) {
            state.result=encode(failure([NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorUnsupportedURL userInfo:nil]));
            return (__bridge_retained void *)state;
        }
        NSMutableURLRequest *request=[NSMutableURLRequest requestWithURL:url];
        request.HTTPMethod=options[@"method"] ?: @"GET";
        request.timeoutInterval=[options[@"timeout"] doubleValue];
        request.cachePolicy=[options[@"cachePolicy"] unsignedIntegerValue];
        request.HTTPShouldHandleCookies=[options[@"cookies"] boolValue];
        request.allowsCellularAccess=[options[@"cellular"] boolValue];
        request.HTTPBody=options[@"body"];
        request.allHTTPHeaderFields=options[@"headers"];
        NSURLSession *session=(__bridge NSURLSession *)sessionHandle;
        __weak ONHTTPResult *weakState=state;
        state.task=[session dataTaskWithRequest:request completionHandler:^(NSData *data,NSURLResponse *response,NSError *error){
            ONHTTPResult *current=weakState;if(!current)return;
            NSMutableDictionary *result=[NSMutableDictionary new];
            if(response) {
                result[@"url"]=response.URL.absoluteString ?: url.absoluteString;
                result[@"mime"]=response.MIMEType ?: @"";
                result[@"encoding"]=response.textEncodingName ?: @"";
                result[@"length"]=@(response.expectedContentLength);
                if([response isKindOfClass:NSHTTPURLResponse.class]) {
                    NSHTTPURLResponse *http=(NSHTTPURLResponse *)response;
                    result[@"status"]=@(http.statusCode);
                    NSMutableDictionary *headers=[NSMutableDictionary new];
                    for(id name in http.allHeaderFields)headers[[name description]]=[http.allHeaderFields[name] description];
                    result[@"headers"]=headers;
                }
            }
            if(error)[result addEntriesFromDictionary:failure(error)];
            else result[@"body"]=data ?: NSData.data;
            NSData *encoded=encode(result);
            [current.lock lock];current.result=encoded;current.task=nil;[current.lock unlock];
        }];
        [state.task resume];return (__bridge_retained void *)state;
    }
}
void *oldnewios_http_result_copy(void *handle,uint32_t *length) {
    @autoreleasepool {
        ONHTTPResult *state=(__bridge ONHTTPResult *)handle;
        [state.lock lock];NSData *result=state.result;[state.lock unlock];
        return copyBytes(result,length);
    }
}
void oldnewios_http_task_destroy(void *handle) {
    if(!handle)return;
    ONHTTPResult *state=(__bridge_transfer ONHTTPResult *)handle;
    [state.lock lock];NSURLSessionDataTask *task=state.task;state.task=nil;[state.lock unlock];
    [task cancel];
}
void oldnewios_http_bytes_free(void *bytes) { free(bytes); }

// A separate, asynchronous public StoreKit query. No Apple ID, DSID, private
// account tokens or subscription leases are extracted or fabricated.
void *oldnewios_cloud_query_start(void) {
    @autoreleasepool {
        ONHTTPResult *state=[ONHTTPResult new];state.lock=[NSLock new];
        SKCloudServiceAuthorizationStatus authorization=SKCloudServiceController.authorizationStatus;
        if(authorization!=SKCloudServiceAuthorizationStatusAuthorized) {
            state.result=encode(@{@"authorization":@(authorization),@"capabilitiesKnown":@NO});
            return (__bridge_retained void *)state;
        }
        SKCloudServiceController *service=[SKCloudServiceController new];
        __weak ONHTTPResult *weakState=state;
        [service requestCapabilitiesWithCompletionHandler:^(SKCloudServiceCapability capabilities,NSError *error){
            ONHTTPResult *current=weakState;if(!current)return;
            NSMutableDictionary *result=[@{@"authorization":@(SKCloudServiceController.authorizationStatus),
                @"capabilitiesKnown":@(!error),@"capabilities":@(capabilities)} mutableCopy];
            if(error)[result addEntriesFromDictionary:failure(error)];
            [service requestStorefrontIdentifierWithCompletionHandler:^(NSString *storefront,NSError *storeError){
                ONHTTPResult *owner=weakState;if(!owner)return;
                if(storefront.length)result[@"storefront"]=storefront;
                if(storeError && !error)[result addEntriesFromDictionary:failure(storeError)];
                [owner.lock lock];owner.result=encode(result);[owner.lock unlock];
            }];
        }];
        return (__bridge_retained void *)state;
    }
}
