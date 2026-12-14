/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>
#import <StoreKit/StoreKit.h>
#import <SystemConfiguration/SystemConfiguration.h>
#import <CoreTelephony/CTTelephonyNetworkInfo.h>
#import <objc/runtime.h>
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

// Cookie validation, parsing, URL matching and accept policies use the same
// native Foundation implementation and ephemeral jar as NSURLSession.
static NSDictionary *cookieProperties(NSHTTPCookie *cookie) {
    NSMutableDictionary *properties=[cookie.properties mutableCopy];
    for (NSString *key in properties.allKeys) {
        id value=properties[key];
        if ([value isKindOfClass:NSURL.class]) properties[key]=[value absoluteString];
    }
    return properties;
}
static NSHTTPCookie *cookieFromProperties(NSDictionary *input) {
    if (![input isKindOfClass:NSDictionary.class]) return nil;
    NSMutableDictionary *properties=[input mutableCopy];
    for (NSString *key in @[NSHTTPCookieOriginURL,NSHTTPCookieCommentURL]) {
        if ([properties[key] isKindOfClass:NSString.class]) {
            NSURL *url=[NSURL URLWithString:properties[key]];
            if (url) properties[key]=url;
            else [properties removeObjectForKey:key];
        }
    }
    return [NSHTTPCookie cookieWithProperties:properties];
}
static NSDictionary *cookieDescription(NSHTTPCookie *cookie) {
    NSMutableDictionary *result=[@{@"properties":cookieProperties(cookie),
        @"name":cookie.name,@"value":cookie.value,@"domain":cookie.domain,@"path":cookie.path,
        @"version":@(cookie.version),@"secure":@(cookie.secure),
        @"httpOnly":@(cookie.HTTPOnly),@"sessionOnly":@(cookie.sessionOnly)} mutableCopy];
    if(cookie.expiresDate) result[@"expiresDate"]=cookie.expiresDate;
    if(cookie.comment) result[@"comment"]=cookie.comment;
    if(cookie.commentURL) result[@"commentURL"]=cookie.commentURL.absoluteString;
    if(cookie.portList) result[@"portList"]=cookie.portList;
    return result;
}
static char cookieScopeKey;
static NSHTTPCookieStorage *cookieStorage(NSURLSession *session,NSString *scope) {
    if(!scope.length)return session.configuration.HTTPCookieStorage;
    @synchronized(session){
        NSMutableDictionary *scopes=objc_getAssociatedObject(session,&cookieScopeKey);
        if(!scopes){scopes=[NSMutableDictionary new];objc_setAssociatedObject(session,&cookieScopeKey,scopes,OBJC_ASSOCIATION_RETAIN_NONATOMIC);}
        NSHTTPCookieStorage *storage=scopes[scope];
        if(!storage){storage=NSURLSessionConfiguration.ephemeralSessionConfiguration.HTTPCookieStorage;scopes[scope]=storage;}
        return storage;
    }
}
// StoreServices treats explicitly stored domains as parent domains. Keep
// this separate from the transport jar's host-only cookies and URL policy.
static BOOL storeCookieMatches(NSHTTPCookie *cookie, NSURL *url) {
    if (cookie.secure && ![url.scheme.lowercaseString isEqual:@"https"]) return NO;
    if (cookie.expiresDate && cookie.expiresDate.timeIntervalSinceNow <= 0) return NO;
    NSString *host = url.host.lowercaseString;
    NSString *domain = cookie.domain.lowercaseString;
    if ([domain hasPrefix:@"."]) domain = [domain substringFromIndex:1];
    if (!host.length || !domain.length) return NO;
    if (![host isEqual:domain] && (![domain containsString:@"."] ||
            ![host hasSuffix:[@"." stringByAppendingString:domain]])) return NO;
    NSString *path = url.path.length ? url.path : @"/";
    return [path hasPrefix:cookie.path];
}
static NSArray *storeCookies(NSURLSession *session, NSDictionary *input) {
    NSURL *url = [NSURL URLWithString:input[@"url"]];
    if (!url.host.length) return @[];
    NSMutableDictionary<NSString *, NSHTTPCookie *> *selected = [NSMutableDictionary new];
    if ([input[@"includeDefault"] boolValue]) {
        for (NSHTTPCookie *cookie in [cookieStorage(session,nil) cookiesForURL:url]) {
            if (!selected[cookie.name]) selected[cookie.name] = cookie;
        }
    }
    // User-specific entries override global entries, which override Foundation.
    NSMutableArray *scopes = [NSMutableArray arrayWithObject:input[@"global"]];
    if ([input[@"scope"] length] && ![input[@"scope"] isEqual:input[@"global"]])
        [scopes addObject:input[@"scope"]];
    for (NSString *scope in scopes) {
        NSMutableDictionary<NSString *, NSHTTPCookie *> *matches = [NSMutableDictionary new];
        for (NSHTTPCookie *cookie in cookieStorage(session,scope).cookies) {
            if (!storeCookieMatches(cookie,url)) continue;
            NSHTTPCookie *other = matches[cookie.name];
            if (!other || cookie.path.length > other.path.length ||
                (cookie.path.length == other.path.length && cookie.domain.length > other.domain.length))
                matches[cookie.name] = cookie;
        }
        [selected addEntriesFromDictionary:matches];
    }
    return selected.allValues;
}
void *oldnewios_http_cookies(void *sessionHandle,const uint8_t *bytes,uint32_t length,uint32_t *outLength) {
    @autoreleasepool {
        NSDictionary *input=[NSPropertyListSerialization propertyListWithData:
            [NSData dataWithBytes:bytes length:length] options:0 format:NULL error:NULL];
        if(![input isKindOfClass:NSDictionary.class])return copyBytes(nil,outLength);
        NSURLSession *session=(__bridge NSURLSession *)sessionHandle;
        NSHTTPCookieStorage *storage=cookieStorage(session,input[@"scope"]);
        NSString *operation=input[@"operation"];
        NSMutableDictionary *result=[NSMutableDictionary new];
        @try {
            if([operation isEqualToString:@"create"]) {
                NSHTTPCookie *cookie=cookieFromProperties(input[@"properties"]);
                if(cookie)result[@"cookie"]=cookieDescription(cookie);
            } else if([operation isEqualToString:@"response"]) {
                NSURL *url=[NSURL URLWithString:input[@"url"] ?: @""];
                NSArray *cookies=url ? [NSHTTPCookie cookiesWithResponseHeaderFields:input[@"headers"] ?: @{} forURL:url] : @[];
                NSMutableArray *values=[NSMutableArray new];
                for(NSHTTPCookie *cookie in cookies)[values addObject:cookieDescription(cookie)];
                result[@"cookies"]=values;
            } else if([operation isEqualToString:@"headers"]) {
                NSMutableArray *cookies=[NSMutableArray new];
                for(NSDictionary *properties in input[@"cookies"]) {
                    NSHTTPCookie *cookie=cookieFromProperties(properties);
                    if(cookie)[cookies addObject:cookie];
                }
                result[@"headers"]=[NSHTTPCookie requestHeaderFieldsWithCookies:cookies];
            } else if([operation isEqualToString:@"get"] || [operation isEqualToString:@"storeQuery"]) {
                NSString *query=input[@"url"];
                NSURL *url=query ? [NSURL URLWithString:query] : nil;
                NSArray *cookies = [operation isEqualToString:@"storeQuery"] ? storeCookies(session,input)
                    : (query ? (url ? [storage cookiesForURL:url] : @[]) : storage.cookies);
                NSMutableArray *values=[NSMutableArray new];
                for(NSHTTPCookie *cookie in cookies)[values addObject:cookieDescription(cookie)];
                result[@"cookies"]=values;
            } else if([operation isEqualToString:@"set"]) {
                NSHTTPCookie *cookie=cookieFromProperties(input[@"properties"]);
                if(cookie)[storage setCookie:cookie];
            } else if([operation isEqualToString:@"setForURL"]) {
                NSMutableArray *cookies=[NSMutableArray new];
                for(NSDictionary *properties in input[@"cookies"]) {
                    NSHTTPCookie *cookie=cookieFromProperties(properties);
                    if(cookie)[cookies addObject:cookie];
                }
                NSURL *url=[NSURL URLWithString:input[@"url"] ?: @""];
                NSURL *main=[NSURL URLWithString:input[@"main"] ?: @""];
                if(url)[storage setCookies:cookies forURL:url mainDocumentURL:main];
            } else if([operation isEqualToString:@"delete"]) {
                NSHTTPCookie *cookie=cookieFromProperties(input[@"properties"]);
                if(cookie)[storage deleteCookie:cookie];
            } else if([operation isEqualToString:@"clearAllScopes"] || [operation isEqualToString:@"removeMatching"]) {
                NSMutableArray *stores=[NSMutableArray new];
                if([input[@"includeDefault"] boolValue])[stores addObject:session.configuration.HTTPCookieStorage];
                NSString *prefix=input[@"scopePrefix"] ?: @"";
                @synchronized(session){NSDictionary *scopes=objc_getAssociatedObject(session,&cookieScopeKey);for(NSString *scope in scopes)if([scope hasPrefix:prefix])[stores addObject:scopes[scope]];}
                NSDictionary *properties=input[@"properties"] ?: @{};
                for(NSHTTPCookieStorage *jar in stores)for(NSHTTPCookie *cookie in jar.cookies){
                    BOOL matches=YES;
                    for(NSString *key in properties)if(![cookie.properties[key] isEqual:properties[key]]){matches=NO;break;}
                    if(matches)[jar deleteCookie:cookie];
                }
            } else if([operation isEqualToString:@"policy"]) {
                if(input[@"policy"])storage.cookieAcceptPolicy=[input[@"policy"] unsignedIntegerValue];
                result[@"policy"]=@(storage.cookieAcceptPolicy);
            }
        } @catch(NSException *exception) {
            result[@"error"]=exception.reason ?: @"Cookie operation failed";
        }
        return copyBytes(encode(result),outLength);
    }
}

// StoreKit's current store is independent of Apple Music authorization.
// Read the local property only; do not initiate a purchase or a cloud request.
void *oldnewios_storefront_copy(uint32_t *length) {
    @autoreleasepool {
        if (@available(iOS 13.0, *)) {
            NSString *identifier = SKPaymentQueue.defaultQueue.storefront.identifier;
            if (identifier.length) {
                return copyBytes([identifier dataUsingEncoding:NSUTF8StringEncoding], length);
            }
        }
        return copyBytes(nil, length);
    }
}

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
