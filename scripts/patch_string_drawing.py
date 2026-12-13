"""Implement the public NSString attributes-based sizing/drawing family."""


def apply(root, replace_once):
    path=root/'src/frameworks/foundation/ns_string.rs'
    replace_once(path,'- (CGSize)sizeWithFont:(id)font {','''- (CGSize)sizeWithAttributes:(id)attrs {
    let value=super::oldnewios_attributed::from_drawing_string(env,this,attrs);
    let size:CGSize=msg![env;value size];release(env,value);size
}
- (CGRect)boundingRectWithSize:(CGSize)limit options:(NSUInteger)options attributes:(id)attrs context:(id)context {
    let value=super::oldnewios_attributed::from_drawing_string(env,this,attrs);
    let rect:CGRect=msg![env;value boundingRectWithSize:limit options:options context:context];release(env,value);rect
}
- (())drawAtPoint:(CGPoint)point withAttributes:(id)attrs {
    let value=super::oldnewios_attributed::from_drawing_string(env,this,attrs);
    ()=msg![env;value drawAtPoint:point];release(env,value);
}
- (())drawInRect:(CGRect)rect withAttributes:(id)attrs {
    let value=super::oldnewios_attributed::from_drawing_string(env,this,attrs);
    ()=msg![env;value drawInRect:rect];release(env,value);
}
- (())drawWithRect:(CGRect)rect options:(NSUInteger)options attributes:(id)attrs context:(id)context {
    let value=super::oldnewios_attributed::from_drawing_string(env,this,attrs);
    ()=msg![env;value drawWithRect:rect options:options context:context];release(env,value);
}
- (CGSize)sizeWithFont:(id)font {''')
