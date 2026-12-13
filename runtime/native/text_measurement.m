/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>

// Guest ranges are already UTF-16. Keep them in that coordinate system even
// when a span contains emoji or combining characters.
uint8_t oldnewios_text_bounds(const uint8_t *data, size_t length,
                             float width, float height, uint32_t options,
                             float minimumScale, float *result) {
    @autoreleasepool {
        @try {
            NSDictionary *input = [NSPropertyListSerialization propertyListWithData:
                [NSData dataWithBytesNoCopy:(void *)data length:length freeWhenDone:NO]
                options:NSPropertyListImmutable format:NULL error:NULL];
            if (!input) return 0;
            NSMutableAttributedString *text = [[NSMutableAttributedString alloc] initWithString:input[@"text"]];
            for (NSDictionary *run in input[@"runs"]) {
                NSUInteger start = [run[@"start"] unsignedIntegerValue];
                NSUInteger end = [run[@"end"] unsignedIntegerValue];
                if (start > end || end > text.length) return 0;
                NSRange range = NSMakeRange(start, end-start);
                CGFloat size = [run[@"size"] doubleValue];
                UIFont *font = run[@"font"] ? [UIFont fontWithName:run[@"font"] size:size] : nil;
                [text addAttribute:NSFontAttributeName value:font ?: [UIFont systemFontOfSize:size] range:range];
                if (run[@"mode"]) {
                    NSMutableParagraphStyle *paragraph = [NSMutableParagraphStyle new];
                    paragraph.lineBreakMode = [run[@"mode"] integerValue];
                    paragraph.alignment = [run[@"alignment"] integerValue];
                    [text addAttribute:NSParagraphStyleAttributeName value:paragraph range:range];
                }
                if (run[@"kern"]) [text addAttribute:NSKernAttributeName value:run[@"kern"] range:range];
            }
            NSStringDrawingContext *context = [NSStringDrawingContext new];
            context.minimumScaleFactor = minimumScale;
            CGRect rect = [text boundingRectWithSize:CGSizeMake(width,height) options:options context:context];
            CGRect total = context.totalBounds;
            CGFloat metrics[] = {rect.origin.x, rect.origin.y, rect.size.width, rect.size.height,
                                 total.origin.x, total.origin.y, total.size.width, total.size.height,
                                 context.actualScaleFactor};
            for (int i=0; i<9; i++) {
                result[i] = (float)metrics[i];
                if (!isfinite(result[i])) return 0;
            }
            return 1;
        } @catch (NSException *exception) {
            return 0;
        }
    }
}
