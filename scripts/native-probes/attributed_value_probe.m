// Independent Foundation oracle: no guest objects or runtime storage.
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface ONAttributedKey : NSObject <NSCopying>
@property(nonatomic,strong) NSMutableAttributedString *text;
@end
@implementation ONAttributedKey
- (NSUInteger)hash {return self.text.hash;}
- (BOOL)isEqual:(id)other {
    return [other isKindOfClass:ONAttributedKey.class] &&
        [self.text isEqualToAttributedString:((ONAttributedKey *)other).text];
}
- (id)copyWithZone:(NSZone *)zone {
    ONAttributedKey *copy=[ONAttributedKey new];copy.text=[self.text mutableCopy];return copy;
}
@end
static NSMutableAttributedString *ONValue(NSString *text,NSString *attribute) {
    return [[NSMutableAttributedString alloc] initWithString:text
        attributes:@{@"test.attribute":[attribute mutableCopy]}];
}
static ONAttributedKey *ONKey(NSMutableAttributedString *text) {
    ONAttributedKey *key=[ONAttributedKey new];key.text=text;return key;
}
uint32_t oldnewios_ci_attributed_values_oracle(void) {
    @autoreleasepool {
        uint32_t passed=0;
        NSMutableAttributedString *a=ONValue(@"abcd",@"one"),*b=ONValue(@"abcd",@"one");
        NSMutableAttributedString *changed=ONValue(@"abcd",@"two"),*different=ONValue(@"abce",@"one");
        if([a isEqual:b] && [b isEqualToAttributedString:a] && a.hash==b.hash)passed|=1;
        if(![a isEqualToAttributedString:different])passed|=2;
        if(![a isEqual:changed])passed|=4;
        NSDictionary *attrs=[b attributesAtIndex:0 effectiveRange:NULL];
        [b setAttributes:attrs range:NSMakeRange(1,2)];
        if([a isEqual:b] && [b isEqual:a])passed|=8;
        if([ONValue(@"",@"one") isEqual:ONValue(@"",@"two")])passed|=16;
        NSMutableAttributedString *emoji=ONValue(@"A😀Z",@"one"),*emojiCopy=[emoji mutableCopy];
        [emojiCopy setAttributes:attrs range:NSMakeRange(1,2)];
        if(emoji.length==4 && [emoji isEqual:emojiCopy])passed|=32;
        NSMutableAttributedString *copied=[a mutableCopy];
        if(copied!=a && [a isEqual:copied] && a.hash==copied.hash)passed|=64;
        NSAttributedString *snapshot=[copied copy];
        NSDictionary *changedAttrs=[changed attributesAtIndex:0 effectiveRange:NULL];
        [copied setAttributes:changedAttrs range:NSMakeRange(0,4)];
        if([snapshot isEqual:a] && ![snapshot isEqual:copied])passed|=128;
        NSMutableDictionary *dictionary=[NSMutableDictionary new];
        dictionary[a]=@"layout";if([dictionary[b] isEqual:@"layout"])passed|=256;
        ONAttributedKey *ka=ONKey(a),*kb=ONKey(b),*kc=ONKey(changed);
        NSMutableDictionary *indexed=[NSMutableDictionary new];indexed[ka]=@"layout";
        if([indexed[ka] isEqual:@"layout"] && [indexed[kb] isEqual:@"layout"])passed|=512;
        if(!indexed[kc])passed|=1024;
        [a setAttributes:changedAttrs range:NSMakeRange(0,4)];
        if([indexed[kb] isEqual:@"layout"] && !indexed[ka])passed|=2048;
        if(![b isEqual:@"abcd"] && ![b isEqual:nil] && ![b isEqualToAttributedString:nil])passed|=4096;
        NSMutableAttributedString *c=[b mutableCopy],*d=[b mutableCopy];
        [c addAttribute:@"extra" value:@"layout" range:NSMakeRange(0,4)];
        [d addAttribute:@"extra" value:@"layout" range:NSMakeRange(0,1)];
        [d addAttribute:@"extra" value:@"layout" range:NSMakeRange(1,3)];
        if([c isEqual:d])passed|=8192;
        NSMutableSet *set=[NSMutableSet new];[set addObject:c];[set addObject:d];
        if(set.count==1)passed|=16384;
        [d setAttributes:changedAttrs range:NSMakeRange(3,1)];
        if(![c isEqual:d] && ![d isEqual:c])passed|=32768;
        return passed;
    }
}
