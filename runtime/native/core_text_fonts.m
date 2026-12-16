/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// Opaque CoreText/Quartz objects and typed attribute data cross this boundary.
// No guest addresses, UIKit views, control skins or guest code enter native APIs.
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#import <UIKit/UIKit.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { ONCTFont=1, ONCTDescriptor=2, ONCGFont=3 };
static id ONCTDecode(NSDictionary *, NSUInteger, NSString *);
static NSDictionary *ONCTEncode(id, NSUInteger, NSString *);
static BOOL ONCTLayoutDraw(uint64_t,uint32_t,uint32_t,int32_t,int32_t,CGContextRef,float *);
static NSDictionary *ONCTNode(NSString *type, id value) {
    return value ? @{ @"type":type, @"value":value } : nil;
}
static id ONCTDecode(NSDictionary *node, NSUInteger depth, NSString *key) {
    if (depth>64 || ![node isKindOfClass:NSDictionary.class]) return nil;
    NSString *type=node[@"type"]; id value=node[@"value"];
    if ([type isEqual:@"scalar"]) {
        if ([key isEqual:(__bridge NSString *)kCTFontMatrixAttribute] &&
            [value isKindOfClass:NSData.class]) {
            if ([value length]!=6*sizeof(float)) return nil;
            float v[6]; [value getBytes:v length:sizeof(v)];
            CGAffineTransform matrix=CGAffineTransformMake(v[0],v[1],v[2],v[3],v[4],v[5]);
            return [NSData dataWithBytes:&matrix length:sizeof(matrix)];
        }
        return [value isKindOfClass:NSString.class] || [value isKindOfClass:NSNumber.class] ||
            [value isKindOfClass:NSData.class] || [value isKindOfClass:NSDate.class] ? value : nil;
    }
    if ([type isEqual:@"url"] && [value isKindOfClass:NSString.class]) return [NSURL URLWithString:value];
    if ([type isEqual:@"native-font"] && [value isKindOfClass:NSNumber.class])
        return (__bridge id)(CTFontRef)(uintptr_t)[value unsignedLongLongValue];
    if (([type isEqual:@"cgcolor"] || [type isEqual:@"uicolor"]) && [value isKindOfClass:NSArray.class] && [value count]==4) {
        CGFloat components[4];for(NSUInteger i=0;i<4;i++)components[i]=[value[i] doubleValue];
        CGColorSpaceRef space=CGColorSpaceCreateDeviceRGB();CGColorRef color=CGColorCreate(space,components);CGColorSpaceRelease(space);
        if([type isEqual:@"uicolor"]){UIColor *result=[UIColor colorWithCGColor:color];CGColorRelease(color);return result;}
        return CFBridgingRelease(color);
    }
    if ([type isEqual:@"paragraph"] && [value isKindOfClass:NSDictionary.class]) {
        NSMutableParagraphStyle *style=[NSMutableParagraphStyle new];
        for(NSString *name in value) {
            if([name isEqual:@"tabStops"]) {
                NSMutableArray *tabs=[NSMutableArray new];
                for(NSDictionary *tab in value[name]) {
                    id options=ONCTDecode(tab[@"options"],depth+1,nil);
                    if(![options isKindOfClass:NSDictionary.class])return nil;
                    [tabs addObject:[[NSTextTab alloc]initWithTextAlignment:[tab[@"alignment"] integerValue]
                        location:[tab[@"location"] doubleValue] options:options]];
                }
                style.tabStops=tabs;
            }else [style setValue:value[name] forKey:name];
        }
        return style;
    }
    if ([type isEqual:@"charset"] && [value isKindOfClass:NSData.class])
        return [NSCharacterSet characterSetWithBitmapRepresentation:value];
    if ([type isEqual:@"array"] && [value isKindOfClass:NSArray.class]) {
        NSMutableArray *result=[NSMutableArray new];
        for (id entry in value) {
            id child=ONCTDecode(entry,depth+1,nil); if(!child)return nil; [result addObject:child];
        }
        return result;
    }
    if ([type isEqual:@"dictionary"] && [value isKindOfClass:NSDictionary.class]) {
        NSMutableDictionary *result=[NSMutableDictionary new];
        for (id name in value) {
            if (![name isKindOfClass:NSString.class]) return nil;
            id child=ONCTDecode(value[name],depth+1,name); if(!child)return nil; result[name]=child;
        }
        return result;
    }
    if ([type isEqual:@"pairs"] && [value isKindOfClass:NSArray.class]) {
        NSMutableDictionary *result=[NSMutableDictionary new];
        for(NSArray *pair in value) {
            if(![pair isKindOfClass:NSArray.class] || pair.count!=2)return nil;
            id key=ONCTDecode(pair[0],depth+1,nil);
            id child=ONCTDecode(pair[1],depth+1,[key isKindOfClass:NSString.class]?key:nil);
            if(!key || !child)return nil;result[key]=child;
        }
        return result;
    }
    if ([type isEqual:@"descriptor"]) {
        id attrs=ONCTDecode(value,depth+1,nil);
        if (![attrs isKindOfClass:NSDictionary.class]) return nil;
        return CFBridgingRelease(CTFontDescriptorCreateWithAttributes((__bridge CFDictionaryRef)attrs));
    }
    return nil;
}
static NSDictionary *ONCTEncode(id value, NSUInteger depth, NSString *key) {
    if (!value || depth>64) return nil;
    if ([value isKindOfClass:NSString.class] || [value isKindOfClass:NSNumber.class] ||
        [value isKindOfClass:NSDate.class]) return ONCTNode(@"scalar",value);
    if ([value isKindOfClass:NSData.class]) {
        if ([key isEqual:(__bridge NSString *)kCTFontMatrixAttribute]) {
            if ([value length]!=sizeof(CGAffineTransform)) return nil;
            CGAffineTransform m; [value getBytes:&m length:sizeof(m)];
            float v[6]={(float)m.a,(float)m.b,(float)m.c,(float)m.d,(float)m.tx,(float)m.ty};
            value=[NSData dataWithBytes:v length:sizeof(v)];
        }
        return ONCTNode(@"scalar",value);
    }
    if ([value isKindOfClass:NSURL.class]) return ONCTNode(@"url",[value absoluteString]);
    if ([value isKindOfClass:NSCharacterSet.class]) return ONCTNode(@"charset",[value bitmapRepresentation]);
    if ([value isKindOfClass:UIColor.class]) {
        // UIColor's public channel conversion also supports extended colors.
        CGFloat r,g,b,a;if(![value getRed:&r green:&g blue:&b alpha:&a])return nil;
        return ONCTNode(@"uicolor",@[@(r),@(g),@(b),@(a)]);
    }
    if ([value isKindOfClass:NSParagraphStyle.class]) {
        NSMutableDictionary *fields=[NSMutableDictionary new];
        for(NSString *name in @[@"alignment",@"firstLineHeadIndent",@"headIndent",@"tailIndent",@"defaultTabInterval",
            @"lineBreakMode",@"lineHeightMultiple",@"maximumLineHeight",@"minimumLineHeight",@"lineSpacing",
            @"paragraphSpacing",@"paragraphSpacingBefore",@"baseWritingDirection",@"hyphenationFactor"])fields[name]=[value valueForKey:name];
        NSMutableArray *tabs=[NSMutableArray new];
        for(NSTextTab *tab in [value tabStops]) {
            id options=ONCTEncode(tab.options,depth+1,nil);if(!options)return nil;
            [tabs addObject:@{@"alignment":@(tab.alignment),@"location":@(tab.location),@"options":options}];
        }
        fields[@"tabStops"]=tabs;return ONCTNode(@"paragraph",fields);
    }
    if ([value isKindOfClass:NSArray.class]) {
        NSMutableArray *result=[NSMutableArray new];
        for (id entry in value) {
            id child=ONCTEncode(entry,depth+1,nil); if(!child)return nil; [result addObject:child];
        }
        return ONCTNode(@"array",result);
    }
    if ([value isKindOfClass:NSDictionary.class]) {
        BOOL strings=YES;for(id name in value)if(![name isKindOfClass:NSString.class]){strings=NO;break;}
        if(!strings) {
            NSMutableArray *pairs=[NSMutableArray new];
            for(id name in value) {
                id key=ONCTEncode(name,depth+1,nil);
                id child=ONCTEncode(value[name],depth+1,[name isKindOfClass:NSString.class]?name:nil);
                if(!key || !child)return nil;[pairs addObject:@[key,child]];
            }
            return ONCTNode(@"pairs",pairs);
        }
        NSMutableDictionary *result=[NSMutableDictionary new];
        for (id name in value) {
            if (![name isKindOfClass:NSString.class]) return nil;
            id child=ONCTEncode(value[name],depth+1,name); if(!child)return nil; result[name]=child;
        }
        return ONCTNode(@"dictionary",result);
    }
    if (CFGetTypeID((__bridge CFTypeRef)value)==CTFontDescriptorGetTypeID()) {
        id attrs=CFBridgingRelease(CTFontDescriptorCopyAttributes((__bridge CTFontDescriptorRef)value));
        return ONCTNode(@"descriptor",ONCTEncode(attrs,depth+1,nil));
    }
    CFTypeID type=CFGetTypeID((__bridge CFTypeRef)value);
    if(type==CTFontGetTypeID()) {
        CTFontRef font=(__bridge CTFontRef)value;CTFontDescriptorRef descriptor=CTFontCopyFontDescriptor(font);
        CFDictionaryRef attrs=CTFontDescriptorCopyAttributes(descriptor);CFRelease(descriptor);
        id encoded=ONCTEncode((__bridge id)attrs,depth+1,nil);CFRelease(attrs);if(!encoded)return nil;
        CGAffineTransform m=CTFontGetMatrix(font);
        return ONCTNode(@"font-description",@{@"attributes":encoded,@"size":@(CTFontGetSize(font)),
            @"matrix":@[@(m.a),@(m.b),@(m.c),@(m.d),@(m.tx),@(m.ty)]});
    }
    if(type==CGColorGetTypeID()) {
        CGColorSpaceRef space=CGColorSpaceCreateDeviceRGB();
        CGColorRef converted=CGColorCreateCopyByMatchingToColorSpace(space,kCGRenderingIntentDefault,(__bridge CGColorRef)value,NULL);
        CGColorSpaceRelease(space);if(!converted)return nil;
        const CGFloat *v=CGColorGetComponents(converted);id result=ONCTNode(@"cgcolor",@[@(v[0]),@(v[1]),@(v[2]),@(v[3])]);
        CGColorRelease(converted);return result;
    }
    NSLog(@"[CORETEXT] unsupported attribute object %@; no replacement value",[value class]);
    return nil;
}
static void *ONCTCopyNode(id object, NSString *key, uint32_t *length) {
    *length=0;
    id node=ONCTEncode(object,0,key); if(!node)return NULL;
    NSData *data=[NSPropertyListSerialization dataWithPropertyList:node
        format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
    if(!data || data.length>UINT32_MAX)return NULL;
    void *bytes=malloc(data.length); if(!bytes)return NULL;
    memcpy(bytes,data.bytes,data.length); *length=(uint32_t)data.length; return bytes;
}
static CGAffineTransform ONCTMatrix(const float *matrix) {
    return matrix ? CGAffineTransformMake(matrix[0],matrix[1],matrix[2],matrix[3],matrix[4],matrix[5]) : CGAffineTransformIdentity;
}
#include "core_text_extended.inc"
uint64_t oldnewios_ct_retain(uint64_t object) { if(object)CFRetain((CFTypeRef)(uintptr_t)object);return object; }
void oldnewios_ct_release(uint64_t object) { if(object)CFRelease((CFTypeRef)(uintptr_t)object); }
void oldnewios_ct_free(void *bytes) { free(bytes); }
uint64_t oldnewios_ct_create(uint32_t op,uint64_t base,uint64_t secondary,const uint8_t *bytes,size_t length,
                            float size,float defaultSize,const float *matrix,uint32_t argument,uint32_t mask,
                            uint32_t inheritZero,uint8_t *zeroSize) {
    *zeroSize=0;
    @autoreleasepool { @try {
        id input=nil;
        if(bytes) {
            id node=[NSPropertyListSerialization propertyListWithData:
                [NSData dataWithBytesNoCopy:(void *)bytes length:length freeWhenDone:NO]
                options:NSPropertyListImmutable format:NULL error:NULL];
            input=ONCTDecode(node,0,nil); if(!input)return 0;
        }
        if(!isfinite(size) || size<0)return 0;
        if(matrix)for(int i=0;i<6;i++)if(!isfinite(matrix[i]))return 0;
        float effective=size;
        if(size==0 && (op==0 || op==1 || op==10 || op==16 || op==17)) {
            CTFontDescriptorRef d=(op==0 || op==17)?(CTFontDescriptorRef)(uintptr_t)base:(CTFontDescriptorRef)(uintptr_t)secondary;
            NSNumber *specified=d?CFBridgingRelease(CTFontDescriptorCopyAttribute(d,kCTFontSizeAttribute)):nil;
            effective=specified?[specified floatValue]:defaultSize;
        }
        BOOL zero=(op==0 || op==1 || op==10 || op==16 || op==17)?effective==0:
            (((op==3 || op==4 || op==18) && size==0 && inheritZero) || (op==23 && inheritZero));
        if(!isfinite(effective) || effective<0)return 0;
        // Public CoreText treats size zero as its default. Represent the old
        // zero-point CF font with a one-point native face and an explicit
        // zero metric scale in the transport, retaining real glyph identity.
        float nativeSize=zero?1:effective;
        CGAffineTransform transform=ONCTMatrix(matrix);
        const CGAffineTransform *p=matrix?&transform:NULL;
        CFTypeRef result=NULL;
        switch(op) {
        case 0: if(base)result=CTFontCreateWithFontDescriptor((CTFontDescriptorRef)(uintptr_t)base,nativeSize,p);break;
        case 1: if([input isKindOfClass:NSString.class])result=CTFontCreateWithName((__bridge CFStringRef)input,nativeSize,p);break;
        case 2: result=CTFontCreateUIFontForLanguage((CTFontUIFontType)argument,size,(__bridge CFStringRef)input);break;
        case 3: if(base)result=CTFontCreateCopyWithAttributes((CTFontRef)(uintptr_t)base,nativeSize,p,(CTFontDescriptorRef)(uintptr_t)secondary);break;
        case 4: if(base)result=CTFontCreateCopyWithSymbolicTraits((CTFontRef)(uintptr_t)base,nativeSize,p,argument,mask);break;
        case 5: if([input isKindOfClass:NSDictionary.class])result=CTFontDescriptorCreateWithAttributes((__bridge CFDictionaryRef)input);break;
        case 6: if([input isKindOfClass:NSDictionary.class] && [input[@"style"] isKindOfClass:NSString.class]) {
            // This requests font metadata only; no host view or layout is used.
            UITraitCollection *traits=[input[@"category"] isKindOfClass:NSString.class] ?
                [UITraitCollection traitCollectionWithPreferredContentSizeCategory:input[@"category"]] : nil;
            UIFontDescriptor *d=[UIFontDescriptor preferredFontDescriptorWithTextStyle:input[@"style"] compatibleWithTraitCollection:traits];
            NSMutableDictionary *attrs=[d.fontAttributes mutableCopy];
            if([input[@"language"] isKindOfClass:NSString.class])attrs[(__bridge NSString *)kCTFontLanguagesAttribute]=@[input[@"language"]];
            if(attrs)result=CTFontDescriptorCreateWithAttributes((__bridge CFDictionaryRef)attrs);
        }break;
        case 7: if(base)result=CTFontDescriptorCreateMatchingFontDescriptor((CTFontDescriptorRef)(uintptr_t)base,
                    [input isKindOfClass:NSArray.class]?(__bridge CFSetRef)[NSSet setWithArray:input]:NULL);break;
        case 8: if([input isKindOfClass:NSString.class])result=CGFontCreateWithFontName((__bridge CFStringRef)input);break;
        case 9: if([input isKindOfClass:NSData.class]) {
            CGDataProviderRef provider=CGDataProviderCreateWithCFData((__bridge CFDataRef)input);
            if(provider){result=CGFontCreateWithDataProvider(provider);CGDataProviderRelease(provider);}
        }break;
        case 10: if(base)result=CTFontCreateWithGraphicsFont((CGFontRef)(uintptr_t)base,nativeSize,p,(CTFontDescriptorRef)(uintptr_t)secondary);break;
        case 11: if(base)result=CTFontDescriptorCreateCopyWithAttributes((CTFontDescriptorRef)(uintptr_t)base,(__bridge CFDictionaryRef)input);break;
        case 12: if(base)result=CGFontCreateCopyWithVariations((CGFontRef)(uintptr_t)base,(__bridge CFDictionaryRef)input);break;
        case 13: if(base)result=CTFontCopyFontDescriptor((CTFontRef)(uintptr_t)base);break;
        case 14: if(base)result=CTFontCopyGraphicsFont((CTFontRef)(uintptr_t)base,NULL);break;
        case 15: if(base) {
            CTFontDescriptorRef attrs=NULL;CGFontRef font=CTFontCopyGraphicsFont((CTFontRef)(uintptr_t)base,&attrs);
            if(font)CGFontRelease(font);result=attrs;
        }break;
        case 16: if([input isKindOfClass:NSString.class])result=CTFontCreateWithNameAndOptions((__bridge CFStringRef)input,nativeSize,p,(CTFontOptions)argument);break;
        case 17: if(base)result=CTFontCreateWithFontDescriptorAndOptions((CTFontDescriptorRef)(uintptr_t)base,nativeSize,p,(CTFontOptions)argument);break;
        case 18: if(base && [input isKindOfClass:NSString.class])result=CTFontCreateCopyWithFamily((CTFontRef)(uintptr_t)base,nativeSize,p,(__bridge CFStringRef)input);break;
        case 19: if(base && [input isKindOfClass:NSString.class])result=CTFontDescriptorCreateCopyWithFamily((CTFontDescriptorRef)(uintptr_t)base,(__bridge CFStringRef)input);break;
        case 20: if(base)result=CTFontDescriptorCreateCopyWithSymbolicTraits((CTFontDescriptorRef)(uintptr_t)base,argument,mask);break;
        case 21: if(base && [input isKindOfClass:NSDictionary.class] && [input[@"identifier"] isKindOfClass:NSNumber.class] && [input[@"value"] isKindOfClass:NSNumber.class])
            result=CTFontDescriptorCreateCopyWithVariation((CTFontDescriptorRef)(uintptr_t)base,(__bridge CFNumberRef)input[@"identifier"],[input[@"value"] doubleValue]);break;
        case 22: if(base && [input isKindOfClass:NSDictionary.class] && [input[@"feature"] isKindOfClass:NSNumber.class] && [input[@"selector"] isKindOfClass:NSNumber.class])
            result=CTFontDescriptorCreateCopyWithFeature((CTFontDescriptorRef)(uintptr_t)base,(__bridge CFNumberRef)input[@"feature"],(__bridge CFNumberRef)input[@"selector"]);break;
        case 23: if(base && [input isKindOfClass:NSDictionary.class]) {
            NSString *text=ONCTStringFromUTF16(input[@"text"]);
            NSInteger location=[input[@"location"] integerValue],length=[input[@"length"] integerValue];
            if(text && location>=0 && length>=0 && (NSUInteger)location<=text.length && (NSUInteger)length<=text.length-(NSUInteger)location)
                result=CTFontCreateForString((CTFontRef)(uintptr_t)base,(__bridge CFStringRef)text,CFRangeMake(location,length));
        }break;
        }
        *zeroSize=zero?1:0;return (uint64_t)(uintptr_t)result;
    } @catch(NSException *exception) {NSLog(@"[CORETEXT] create operation %u: %@",op,exception.reason);return 0;} }
}
double oldnewios_ct_metric(uint64_t object,uint32_t kind,uint32_t metric) {
    if(!object)return 0;
    if(kind==ONCTFont) {
        CTFontRef font=(CTFontRef)(uintptr_t)object;
        switch(metric) {
        case 0:return CTFontGetSize(font);case 1:return CTFontGetAscent(font);case 2:return CTFontGetDescent(font);
        case 3:return CTFontGetLeading(font);case 4:return CTFontGetCapHeight(font);case 5:return CTFontGetXHeight(font);
        case 6:return CTFontGetUnderlinePosition(font);case 7:return CTFontGetUnderlineThickness(font);
        case 8:return CTFontGetSlantAngle(font);case 9:return CTFontGetGlyphCount(font);
        case 10:return CTFontGetUnitsPerEm(font);case 11:return CTFontGetSymbolicTraits(font);case 13:return CTFontGetStringEncoding(font);
        }
    } else if(kind==ONCGFont) {
        CGFontRef font=(CGFontRef)(uintptr_t)object;
        switch(metric) {
        case 1:return CGFontGetAscent(font);case 2:return CGFontGetDescent(font);case 3:return CGFontGetLeading(font);
        case 4:return CGFontGetCapHeight(font);case 5:return CGFontGetXHeight(font);case 8:return CGFontGetItalicAngle(font);
        case 9:return CGFontGetNumberOfGlyphs(font);case 10:return CGFontGetUnitsPerEm(font);
        case 12:return CGFontGetStemV(font);
        }
    }
    return NAN;
}
int oldnewios_ct_geometry(uint64_t object,uint32_t kind,uint32_t geometry,float *out) {
    if(!object || !out)return 0;
    if(geometry==0 && kind==ONCTFont) {
        CGAffineTransform m=CTFontGetMatrix((CTFontRef)(uintptr_t)object);
        out[0]=m.a;out[1]=m.b;out[2]=m.c;out[3]=m.d;out[4]=m.tx;out[5]=m.ty;return 1;
    }
    if(geometry==1 && (kind==ONCTFont || kind==ONCGFont)) {
        CGRect r=kind==ONCTFont?CTFontGetBoundingBox((CTFontRef)(uintptr_t)object):CGFontGetFontBBox((CGFontRef)(uintptr_t)object);
        out[0]=r.origin.x;out[1]=r.origin.y;out[2]=r.size.width;out[3]=r.size.height;return 1;
    }
    return 0;
}
void *oldnewios_ct_copy_value(uint64_t object,uint32_t kind,uint32_t op,
                             const uint8_t *keyBytes,size_t keyLength,uint32_t argument,uint32_t options,uint32_t *length) {
    *length=0;if(!object)return NULL;
    @autoreleasepool { @try {
        NSString *key=keyBytes?[[NSString alloc]initWithBytes:keyBytes length:keyLength encoding:NSUTF8StringEncoding]:nil;
        id result=nil;
        if(kind==ONCTDescriptor) {
            if(op==0)result=CFBridgingRelease(CTFontDescriptorCopyAttributes((CTFontDescriptorRef)(uintptr_t)object));
            else if(op==1 && key)result=CFBridgingRelease(CTFontDescriptorCopyAttribute((CTFontDescriptorRef)(uintptr_t)object,(__bridge CFStringRef)key));
            else if(op==2) {
                id keys=nil;
                if(keyBytes)keys=ONCTDecode([NSPropertyListSerialization propertyListWithData:
                    [NSData dataWithBytesNoCopy:(void *)keyBytes length:keyLength freeWhenDone:NO]
                    options:NSPropertyListImmutable format:NULL error:NULL],0,nil);
                if(keyBytes && ![keys isKindOfClass:NSArray.class])return NULL;
                result=CFBridgingRelease(CTFontDescriptorCreateMatchingFontDescriptors((CTFontDescriptorRef)(uintptr_t)object,
                    keys?(__bridge CFSetRef)[NSSet setWithArray:keys]:NULL));
                key=nil;
            }
        } else if(kind==ONCTFont) {
            CTFontRef font=(CTFontRef)(uintptr_t)object;
            switch(op) {
            case 1:if(key)result=CFBridgingRelease(CTFontCopyAttribute(font,(__bridge CFStringRef)key));break;
            case 2:result=CFBridgingRelease(CTFontCopyFamilyName(font));break;
            case 3:result=CFBridgingRelease(CTFontCopyPostScriptName(font));break;
            case 4:result=CFBridgingRelease(CTFontCopyFullName(font));break;
            case 5:result=CFBridgingRelease(CTFontCopyDisplayName(font));break;
            case 6:result=CFBridgingRelease(CTFontCopyTraits(font));break;
            case 7:result=CFBridgingRelease(CTFontCopyTable(font,argument,(CTFontTableOptions)options));break;
            case 8:if(key)result=CFBridgingRelease(CTFontCopyName(font,(__bridge CFStringRef)key));break;
            case 9:result=CFBridgingRelease(CTFontCopyCharacterSet(font));break;
            case 10:result=CFBridgingRelease(CTFontCopySupportedLanguages(font));break;
            case 11:result=CFBridgingRelease(CTFontCopyVariationAxes(font));break;
            case 12:result=CFBridgingRelease(CTFontCopyVariation(font));break;
            case 13:result=CFBridgingRelease(CTFontCopyFeatures(font));break;
            case 14:result=CFBridgingRelease(CTFontCopyFeatureSettings(font));break;
            case 15:{
                id languages=nil;
                if(keyBytes)languages=ONCTDecode([NSPropertyListSerialization propertyListWithData:
                    [NSData dataWithBytesNoCopy:(void *)keyBytes length:keyLength freeWhenDone:NO] options:NSPropertyListImmutable format:NULL error:NULL],0,nil);
                if(keyBytes && ![languages isKindOfClass:NSArray.class])return NULL;
                result=CFBridgingRelease(CTFontCopyDefaultCascadeListForLanguages(font,(__bridge CFArrayRef)languages));key=nil;
            }break;
            case 16:if(key) {
                CFStringRef actualLanguage=NULL;CFStringRef name=CTFontCopyLocalizedName(font,(__bridge CFStringRef)key,&actualLanguage);
                NSMutableDictionary *fields=[NSMutableDictionary new];
                if(name)fields[@"name"]=CFBridgingRelease(name);
                if(actualLanguage)fields[@"language"]=CFBridgingRelease(actualLanguage);result=fields;
            }break;
            }
        } else if(kind==ONCGFont) {
            CGFontRef font=(CGFontRef)(uintptr_t)object;
            switch(op) {
            case 3:result=CFBridgingRelease(CGFontCopyPostScriptName(font));break;
            case 4:result=CFBridgingRelease(CGFontCopyFullName(font));break;
            case 7:result=CFBridgingRelease(CGFontCopyTableForTag(font,argument));break;
            case 9:result=CFBridgingRelease(CGFontCopyTableTags(font));break;
            case 10:result=CFBridgingRelease(CGFontCopyGlyphNameForGlyph(font,(CGGlyph)argument));break;
            }
        }
        return ONCTCopyNode(result,key,length);
    } @catch(NSException *exception) {NSLog(@"[CORETEXT] copy operation %u: %@",op,exception.reason);return NULL;} }
}
int oldnewios_ct_characters(uint64_t object,uint32_t kind,const uint16_t *chars,uint16_t *glyphs,uint32_t count) {
    if(!object || (count&&(!chars||!glyphs)))return 0;
    CTFontRef font=kind==ONCTFont?(CTFontRef)(uintptr_t)object:
        CTFontCreateWithGraphicsFont((CGFontRef)(uintptr_t)object,1,NULL,NULL);
    if(!font)return 0;
    bool result=CTFontGetGlyphsForCharacters(font,chars,glyphs,count);
    if(kind!=ONCTFont)CFRelease(font);return result;
}
double oldnewios_ct_glyph_metrics(uint64_t object,uint32_t kind,int32_t orientation,
                                 const uint16_t *glyphs,uint32_t count,uint32_t op,uint32_t options,float *out) {
    if(!object || (count&&!glyphs) || orientation<0 || orientation>2)return NAN;
    @autoreleasepool {
        if(kind==ONCGFont) {
            if(op==0) {
                NSMutableData *buffer=[NSMutableData dataWithLength:(size_t)count*sizeof(int)];
                int *values=buffer.mutableBytes;
                if(!CGFontGetGlyphAdvances((CGFontRef)(uintptr_t)object,glyphs,count,values))return NAN;
                double total=0;for(uint32_t i=0;i<count;i++){total+=values[i];if(out){out[i*2]=values[i];out[i*2+1]=0;}}return total;
            }
            NSMutableData *buffer=[NSMutableData dataWithLength:(size_t)count*sizeof(CGRect)];
            CGRect *values=buffer.mutableBytes;
            if(!CGFontGetGlyphBBoxes((CGFontRef)(uintptr_t)object,glyphs,count,values))return NAN;
            if(out)for(uint32_t i=0;i<count;i++){out[i*4]=values[i].origin.x;out[i*4+1]=values[i].origin.y;out[i*4+2]=values[i].size.width;out[i*4+3]=values[i].size.height;}return 0;
        }
        CTFontRef font=(CTFontRef)(uintptr_t)object;
        if(op==0) {
            NSMutableData *buffer=[NSMutableData dataWithLength:(size_t)count*sizeof(CGSize)];
            CGSize *values=buffer.mutableBytes;
            double total=CTFontGetAdvancesForGlyphs(font,(CTFontOrientation)orientation,glyphs,values,count);
            if(out)for(uint32_t i=0;i<count;i++){out[i*2]=values[i].width;out[i*2+1]=values[i].height;}return total;
        }
        NSMutableData *buffer=[NSMutableData dataWithLength:(size_t)count*sizeof(CGRect)];
        CGRect *values=buffer.mutableBytes;
        CGRect total=op==2?CTFontGetOpticalBoundsForGlyphs(font,glyphs,values,count,options):
            CTFontGetBoundingRectsForGlyphs(font,(CTFontOrientation)orientation,glyphs,values,count);
        if(out) {
            out[0]=total.origin.x;out[1]=total.origin.y;out[2]=total.size.width;out[3]=total.size.height;
            for(uint32_t i=0;i<count;i++){out[(i+1)*4]=values[i].origin.x;out[(i+1)*4+1]=values[i].origin.y;out[(i+1)*4+2]=values[i].size.width;out[(i+1)*4+3]=values[i].size.height;}
        }return 0;
    }
}
uint16_t oldnewios_ct_named_glyph(uint64_t object,uint32_t kind,const uint8_t *name,size_t length) {
    @autoreleasepool {
        NSString *string=[[NSString alloc]initWithBytes:name length:length encoding:NSUTF8StringEncoding];
        if(!object || !string)return 0;
        return kind==ONCTFont?CTFontGetGlyphWithName((CTFontRef)(uintptr_t)object,(__bridge CFStringRef)string):
            CGFontGetGlyphWithGlyphName((CGFontRef)(uintptr_t)object,(__bridge CFStringRef)string);
    }
}
int oldnewios_ct_equal(uint64_t a,uint64_t b) {return a&&b&&CFEqual((CFTypeRef)(uintptr_t)a,(CFTypeRef)(uintptr_t)b);}
uint64_t oldnewios_ct_hash(uint64_t object) {return object?CFHash((CFTypeRef)(uintptr_t)object):0;}

// The existing guest bitmap is already mapped into native memory. Quartz
// writes it directly, using the guest CTM/text matrix, blend and font state.
// Legacy glyph functions still exist in the host framework; invoke them
// instead of approximating their advance and text-position semantics.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
int oldnewios_ct_draw(uint64_t object,uint32_t kind,uint8_t *pixels,uint32_t width,uint32_t height,
                     uint32_t row,uint32_t bits,uint32_t info,int32_t gray,const float *state,
                     int32_t mode,int32_t blend,int32_t shadow,int32_t intent,uint32_t operation,
                     const uint16_t *glyphs,const float *locations,uint32_t count,int32_t rangeLocation,int32_t rangeLength,float *position) {
    if(!object || !pixels || !state || !position || (count&&!glyphs) || mode<0 || mode>7)return 0;
    if((operation==0 || count) && !locations)return 0;
    for(int i=0;i<31;i++)if(!isfinite(state[i]))return 0;
    if(state[21]<0)return 0;
    // Layout drawing can re-enter a guest glyph interface and yield. Keep
    // the native host's outer pool; do not nest a pool across that callback.
    {
        CGColorSpaceRef space=(info&31)==kCGImageAlphaOnly?NULL:(gray?CGColorSpaceCreateDeviceGray():CGColorSpaceCreateDeviceRGB());
        CGContextRef context=CGBitmapContextCreate(pixels,width,height,bits,row,space,info);
        if(space)CGColorSpaceRelease(space);if(!context)return 0;
        CGContextConcatCTM(context,CGAffineTransformMake(state[0],state[1],state[2],state[3],state[4],state[5]));
        CGContextSetTextMatrix(context,CGAffineTransformMake(state[6],state[7],state[8],state[9],state[10],state[11]));
        CGContextSetRGBFillColor(context,state[12],state[13],state[14],state[15]);
        CGContextSetRGBStrokeColor(context,state[16],state[17],state[18],state[19]);
        CGContextSetAlpha(context,state[20]);CGContextSetFontSize(context,state[21]);
        CGContextSetCharacterSpacing(context,state[22]);CGContextSetLineWidth(context,state[23]);
        CGContextSetTextDrawingMode(context,(CGTextDrawingMode)mode);
        CGContextSetBlendMode(context,(CGBlendMode)blend);CGContextSetRenderingIntent(context,(CGColorRenderingIntent)intent);
        if(shadow) {
            CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();CGFloat rgba[4]={state[27],state[28],state[29],state[30]};
            CGColorRef color=CGColorCreate(colors,rgba);
            CGContextSetShadowWithColor(context,CGSizeMake(state[24],state[25]),state[26],color);
            CGColorRelease(color);CGColorSpaceRelease(colors);
        }
        BOOL ok=YES;
        if(operation>=4) {
            if(!ONCTLayoutDraw(object,kind,operation,rangeLocation,rangeLength,context,position+2))ok=NO;
        } else if(operation==3 && kind==ONCTFont) {
            NSMutableData *data=[NSMutableData dataWithLength:(size_t)count*sizeof(CGPoint)];CGPoint *points=data.mutableBytes;
            for(uint32_t i=0;i<count;i++)points[i]=CGPointMake(locations[i*2],locations[i*2+1]);
            CTFontDrawGlyphs((CTFontRef)(uintptr_t)object,glyphs,points,count,context);
        } else if(kind==ONCGFont) {
            CGContextSetFont(context,(CGFontRef)(uintptr_t)object);
            if(operation==0)CGContextShowGlyphsAtPoint(context,locations[0],locations[1],glyphs,count);
            else if(operation==1) {
                NSMutableData *data=[NSMutableData dataWithLength:(size_t)count*sizeof(CGPoint)];CGPoint *points=data.mutableBytes;
                for(uint32_t i=0;i<count;i++)points[i]=CGPointMake(locations[i*2],locations[i*2+1]);
                CGContextShowGlyphsAtPositions(context,glyphs,points,count);
            } else if(operation==2) {
                NSMutableData *data=[NSMutableData dataWithLength:(size_t)count*sizeof(CGSize)];CGSize *advances=data.mutableBytes;
                for(uint32_t i=0;i<count;i++)advances[i]=CGSizeMake(locations[i*2],locations[i*2+1]);
                CGContextShowGlyphsWithAdvances(context,glyphs,advances,count);
            } else ok=NO;
        } else ok=NO;
        CGPoint next=CGContextGetTextPosition(context);position[0]=next.x;position[1]=next.y;
        CGContextRelease(context);return ok?1:0;
    }
}
#pragma clang diagnostic pop

#include "core_text_layout.inc"
#include "core_text_glyph_storage.inc"
#include "core_text_private_layout.inc"
#include "core_text_mutable_layout.inc"
