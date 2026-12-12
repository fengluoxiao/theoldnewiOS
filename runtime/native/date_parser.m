/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>

static NSDateFormatter *dateParser(NSData *configuration) {
    static NSCache<NSData *, NSDateFormatter *> *cache;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        cache = [NSCache new];
        cache.countLimit = 32;
    });
    NSDateFormatter *formatter = [cache objectForKey:configuration];
    if (formatter) return formatter;
    NSDictionary *c = [NSPropertyListSerialization propertyListWithData:configuration
        options:NSPropertyListImmutable format:NULL error:NULL];
    if (![c isKindOfClass:NSDictionary.class]) return nil;
    formatter = [NSDateFormatter new];
    if (c[@"locale"]) formatter.locale = [NSLocale localeWithLocaleIdentifier:c[@"locale"]];
    if (c[@"offset"]) {
        NSTimeZone *zone = c[@"zone"] ? [NSTimeZone timeZoneWithName:c[@"zone"]] : nil;
        formatter.timeZone = zone ?: [NSTimeZone timeZoneForSecondsFromGMT:[c[@"offset"] integerValue]];
    }
    formatter.lenient = [c[@"lenient"] boolValue];
    formatter.dateStyle = [c[@"dateStyle"] unsignedIntegerValue];
    formatter.timeStyle = [c[@"timeStyle"] unsignedIntegerValue];
    if (c[@"format"]) formatter.dateFormat = c[@"format"];
    if (c[@"defaultDate"]) formatter.defaultDate = c[@"defaultDate"];
    if (c[@"twoDigitStartDate"]) formatter.twoDigitStartDate = c[@"twoDigitStartDate"];
    if (c[@"AMSymbol"]) formatter.AMSymbol = c[@"AMSymbol"];
    if (c[@"PMSymbol"]) formatter.PMSymbol = c[@"PMSymbol"];
    if (c[@"shortMonthSymbols"]) formatter.shortMonthSymbols = c[@"shortMonthSymbols"];
    if (c[@"monthSymbols"]) formatter.monthSymbols = c[@"monthSymbols"];
    if (c[@"shortWeekdaySymbols"]) formatter.shortWeekdaySymbols = c[@"shortWeekdaySymbols"];
    if (c[@"weekdaySymbols"]) formatter.weekdaySymbols = c[@"weekdaySymbols"];
    // An implicit locale/time zone must track changes in the user's settings.
    if (c[@"locale"] && c[@"offset"]) [cache setObject:formatter forKey:configuration];
    return formatter;
}

uint8_t oldnewios_parse_date(const uint8_t *config, size_t configLength,
                             const uint8_t *bytes, size_t length, double *result) {
    @autoreleasepool {
        @try {
            NSData *key = [NSData dataWithBytes:config length:configLength];
            NSString *text = [[NSString alloc] initWithBytes:bytes length:length encoding:NSUTF8StringEncoding];
            if (!text) return 0;
            NSDate *date = [dateParser(key) dateFromString:text];
            if (!date) return 0;
            *result = date.timeIntervalSinceReferenceDate;
            return 1;
        } @catch (NSException *exception) {
            return 0;
        }
    }
}
