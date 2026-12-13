/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>

// Guest ranges are already UTF-16. Keep them in that coordinate system even
// when a span contains emoji or combining characters.
uint8_t oldnewios_text_bounds(const uint8_t *data, size_t length,
                             float width, float height, uint32_t options,
                             float minimumScale, float *result,
                             uint8_t *pixels, uint32_t pixelWidth, uint32_t pixelHeight) {
    @autoreleasepool {
        @try {
            NSDictionary *input = [NSPropertyListSerialization propertyListWithData:
                [NSData dataWithBytesNoCopy:(void *)data length:length freeWhenDone:NO]
                options:NSPropertyListImmutable format:NULL error:NULL];
            if (!input) return 0;
            NSMutableAttributedString *text = [[NSMutableAttributedString alloc] initWithString:input[@"text"]];
            NSUInteger lines = [input[@"lines"] unsignedIntegerValue];
            BOOL wraps = [input[@"wraps"] boolValue];
            NSLineBreakMode lastLine = (options & NSStringDrawingTruncatesLastVisibleLine)
                ? NSLineBreakByTruncatingTail : NSLineBreakByClipping;
            for (NSDictionary *run in input[@"runs"]) {
                NSUInteger start = [run[@"start"] unsignedIntegerValue];
                NSUInteger end = [run[@"end"] unsignedIntegerValue];
                if (start > end || end > text.length) return 0;
                NSRange range = NSMakeRange(start, end-start);
                CGFloat size = [run[@"size"] doubleValue];
                UIFont *font = run[@"font"] ? [UIFont fontWithName:run[@"font"] size:size] : nil;
                font=font ?: [UIFont systemFontOfSize:size];
                if(run[@"fontTraits"] || run[@"fontFeatures"]) {
                    NSMutableDictionary *attributes=[font.fontDescriptor.fontAttributes mutableCopy];
                    if([run[@"fontTraits"] isKindOfClass:NSDictionary.class]) {
                        NSMutableDictionary *traits=[attributes[UIFontDescriptorTraitsAttribute] mutableCopy] ?: [NSMutableDictionary new];
                        [traits addEntriesFromDictionary:run[@"fontTraits"]];attributes[UIFontDescriptorTraitsAttribute]=traits;
                    }
                    if([run[@"fontFeatures"] isKindOfClass:NSArray.class])attributes[UIFontDescriptorFeatureSettingsAttribute]=run[@"fontFeatures"];
                    UIFontDescriptor *descriptor=[UIFontDescriptor fontDescriptorWithFontAttributes:attributes];
                    font=[UIFont fontWithDescriptor:descriptor size:size] ?: font;
                }
                [text addAttribute:NSFontAttributeName value:font range:range];
                NSArray<NSNumber *> *rgba = run[@"rgba"];
                if (rgba.count == 4) {
                    UIColor *color = [UIColor colorWithRed:rgba[0].doubleValue green:rgba[1].doubleValue
                                                     blue:rgba[2].doubleValue alpha:rgba[3].doubleValue];
                    [text addAttribute:NSForegroundColorAttributeName value:color range:range];
                }
                if (run[@"mode"]) {
                    NSMutableParagraphStyle *paragraph = [NSMutableParagraphStyle new];
                    paragraph.lineBreakMode = [run[@"mode"] integerValue];
                    if (wraps && paragraph.lineBreakMode >= NSLineBreakByTruncatingHead) {
                        lastLine = paragraph.lineBreakMode;
                        paragraph.lineBreakMode = NSLineBreakByWordWrapping;
                        options |= NSStringDrawingTruncatesLastVisibleLine;
                    }
                    paragraph.alignment = [run[@"alignment"] integerValue];
                    [text addAttribute:NSParagraphStyleAttributeName value:paragraph range:range];
                }
                if (run[@"kern"]) [text addAttribute:NSKernAttributeName value:run[@"kern"] range:range];
            }
            NSStringDrawingContext *context = [NSStringDrawingContext new];
            context.minimumScaleFactor = minimumScale;
            CGSize limit = CGSizeMake(width, height);
            CGRect rect = [text boundingRectWithSize:limit options:options context:context];
            CGRect total = context.totalBounds;
            CGFloat scale = context.actualScaleFactor;
            CGFloat baseline = 0;
            NSLayoutManager *layout = nil;
            __attribute__((objc_precise_lifetime)) NSTextStorage *storage = nil;
            NSRange glyphs = NSMakeRange(0, 0);
            // Use public TextKit for a finite line count. Keep storage alive
            // through drawing: the layout manager doesn't own its storage.
            if (text.length && width > 0 && height > 0 &&
                ((lines && (options & NSStringDrawingUsesLineFragmentOrigin)) || [input[@"baseline"] boolValue])) {
                storage = [[NSTextStorage alloc] initWithAttributedString:text];
                layout = [NSLayoutManager new];
                layout.usesFontLeading = (options & NSStringDrawingUsesFontLeading) != 0;
                [storage addLayoutManager:layout];
                NSTextContainer *container = [[NSTextContainer alloc] initWithSize:limit];
                container.lineFragmentPadding = 0;
                container.maximumNumberOfLines = lines;
                container.lineBreakMode = lastLine;
                [layout addTextContainer:container];
                glyphs = [layout glyphRangeForTextContainer:container];
                if (glyphs.length) {
                    baseline = [layout locationForGlyphAtIndex:glyphs.location].y;
                    if (lines && (options & NSStringDrawingUsesLineFragmentOrigin)) {
                        rect = total = [layout usedRectForTextContainer:container];
                        scale = 1;
                    } else {
                        layout = nil;
                    }
                } else {
                    layout = nil;
                }
            }
            CGFloat metrics[] = {rect.origin.x, rect.origin.y, rect.size.width, rect.size.height,
                                 total.origin.x, total.origin.y, total.size.width, total.size.height,
                                 scale, baseline};
            for (int i=0; i<10; i++) {
                result[i] = (float)metrics[i];
                if (!isfinite(result[i])) return 0;
            }
            if (pixels) {
                CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
                CGContextRef bitmap = CGBitmapContextCreate(pixels, pixelWidth, pixelHeight, 8,
                    pixelWidth * 4, space, kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
                CGColorSpaceRelease(space);
                if (!bitmap) return 0;
                // CGContextDrawImage on the guest flips image rows. Keep the
                // native bitmap in Quartz coordinates to cancel that flip.
                CGContextScaleCTM(bitmap, pixelWidth / (CGFloat)width, pixelHeight / (CGFloat)height);
                UIGraphicsPushContext(bitmap);
                @try {
                    if (layout) {
                        [layout drawBackgroundForGlyphRange:glyphs atPoint:CGPointZero];
                        [layout drawGlyphsForGlyphRange:glyphs atPoint:CGPointZero];
                    } else {
                        [text drawWithRect:(CGRect){CGPointZero,limit} options:options context:context];
                    }
                } @finally {
                    UIGraphicsPopContext();
                    CGContextRelease(bitmap);
                }
            }
            (void)storage;
            return 1;
        } @catch (NSException *exception) {
            return 0;
        }
    }
}
