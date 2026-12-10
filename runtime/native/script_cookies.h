/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// Per-application cookie storage for legacy script setters and NSURLSession.
// Use the public parser and cookie representation; never share other apps' jar.
static NSString *cookieStorageKey(ONApplicationScript *state) {
    NSString *scope=state.configuration[@"storageNamespace"];
    return scope?[ @"oldnewios.script.cookies." stringByAppendingString:scope]:nil;
}
static void saveScriptCookies(ONApplicationScript *state) {
    NSDate *now=NSDate.date;
    NSIndexSet *expired=[state.cookies indexesOfObjectsPassingTest:^BOOL(NSHTTPCookie *c,NSUInteger index,BOOL *stop){return c.expiresDate&&[c.expiresDate compare:now]!=NSOrderedDescending;}];
    [state.cookies removeObjectsAtIndexes:expired];
    NSString *key=cookieStorageKey(state);if(!key)return;
    NSMutableArray *records=[NSMutableArray new];
    for(NSHTTPCookie *cookie in state.cookies) {
        if(cookie.sessionOnly)continue;
        NSMutableDictionary *record=[@{NSHTTPCookieName:cookie.name,NSHTTPCookieValue:cookie.value,NSHTTPCookieDomain:cookie.domain,NSHTTPCookiePath:cookie.path} mutableCopy];
        if(cookie.expiresDate)record[NSHTTPCookieExpires]=cookie.expiresDate;
        if(cookie.secure)record[NSHTTPCookieSecure]=@"TRUE";
        [records addObject:record];
    }
    [NSUserDefaults.standardUserDefaults setObject:records forKey:key];
}
static void restoreScriptCookies(ONApplicationScript *state) {
    [state.cookies removeAllObjects];NSString *key=cookieStorageKey(state);if(!key)return;
    for(NSDictionary *record in [NSUserDefaults.standardUserDefaults arrayForKey:key]) {
        NSHTTPCookie *cookie=[NSHTTPCookie cookieWithProperties:record];
        if(cookie)[state.cookies addObject:cookie];
    }
    saveScriptCookies(state);
}
static void storeScriptCookies(ONApplicationScript *state,NSArray<NSHTTPCookie *> *cookies) {
    for(NSHTTPCookie *cookie in cookies) {
        NSIndexSet *previous=[state.cookies indexesOfObjectsPassingTest:^BOOL(NSHTTPCookie *old,NSUInteger index,BOOL *stop){return [old.name isEqualToString:cookie.name]&&[old.domain isEqualToString:cookie.domain]&&[old.path isEqualToString:cookie.path];}];
        [state.cookies removeObjectsAtIndexes:previous];
        if(state.cookies.count<1024)[state.cookies addObject:cookie];
    }
    saveScriptCookies(state);
}
static NSString *scriptCookieString(ONApplicationScript *state,NSURL *url) {
    NSDate *now=NSDate.date;NSMutableArray *selected=[NSMutableArray new];
    for(NSHTTPCookie *cookie in state.cookies) {
        if(cookie.expiresDate&&[cookie.expiresDate compare:now]!=NSOrderedDescending)continue;
        if(url) {
            NSString *domain=cookie.domain.lowercaseString;
            if([domain hasPrefix:@"."])domain=[domain substringFromIndex:1];
            NSString *host=url.host.lowercaseString;
            if(![host isEqualToString:domain]&&![host hasSuffix:[@"." stringByAppendingString:domain]])continue;
            NSString *path=url.path.length?url.path:@"/",*base=cookie.path.length?cookie.path:@"/";
            if(![path hasPrefix:base])continue;
            if(path.length>base.length&&![base hasSuffix:@"/"]&&[path characterAtIndex:base.length]!='/')continue;
            if(cookie.secure&&![url.scheme.lowercaseString isEqualToString:@"https"])continue;
        }
        [selected addObject:cookie];
    }
    [selected sortUsingComparator:^NSComparisonResult(NSHTTPCookie *a,NSHTTPCookie *b){return a.path.length>b.path.length?NSOrderedAscending:a.path.length<b.path.length?NSOrderedDescending:NSOrderedSame;}];
    return [NSHTTPCookie requestHeaderFieldsWithCookies:selected][@"Cookie"]?:@"";
}
static void setScriptCookie(ONApplicationScript *state,JSValue *value) {
    if(value.isString) {
        NSArray *cookies=[NSHTTPCookie cookiesWithResponseHeaderFields:@{@"Set-Cookie":value.toString} forURL:[NSURL URLWithString:@"https://itunes.apple.com/"]];
        storeScriptCookies(state,cookies);return;
    }
    if(value.isNull||value.isUndefined||!value.isObject)return;
    NSDictionary *record=value.toDictionary;
    if(![record[@"name"] isKindOfClass:NSString.class]||![record[@"value"] isKindOfClass:NSString.class]||![record[@"domain"] isKindOfClass:NSString.class])return;
    NSMutableDictionary *properties=[@{NSHTTPCookieName:record[@"name"],NSHTTPCookieValue:record[@"value"],NSHTTPCookieDomain:record[@"domain"],NSHTTPCookiePath:record[@"path"]?:@"/"} mutableCopy];
    if([record[@"secure"] boolValue])properties[NSHTTPCookieSecure]=@"TRUE";
    id expiry=record[@"expires"];
    if([expiry isKindOfClass:NSDate.class])properties[NSHTTPCookieExpires]=expiry;
    else if([expiry isKindOfClass:NSString.class]) {
        NSDateFormatter *formatter=[NSDateFormatter new];formatter.locale=[NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];formatter.timeZone=[NSTimeZone timeZoneForSecondsFromGMT:0];
        for(NSString *format in @[@"EEE, dd MMM yyyy HH:mm:ss zzz",@"EEEE, dd-MMM-yy HH:mm:ss zzz",@"EEE MMM d HH:mm:ss yyyy"]) {
            formatter.dateFormat=format;NSDate *date=[formatter dateFromString:expiry];if(date){properties[NSHTTPCookieExpires]=date;break;}
        }
    }
    NSHTTPCookie *cookie=[NSHTTPCookie cookieWithProperties:properties];if(cookie)storeScriptCookies(state,@[cookie]);
}
