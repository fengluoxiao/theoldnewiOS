"""Preserve CALayer contentsScale and use it for EAGL drawable pixel sizes."""


def apply(root, replace_once):
    path=root/'src/frameworks/core_animation/ca_layer.rs'
    replace_once(path,'pub(super) struct CALayerHostObject {',
                 'pub(super) struct CALayerHostObject {\n    contents_scale: CGFloat,')
    replace_once(path,'    let host_object = Box::new(CALayerHostObject {',
                 '    let host_object = Box::new(CALayerHostObject {\n        contents_scale: 1.0,')
    replace_once(path,'- (())dealloc {','''- (CGFloat)contentsScale {
    let scale=env.objc.borrow::<CALayerHostObject>(this).contents_scale;
    if scale.is_finite() && scale>0.0 {scale}else{1.0}
}
- (())setContentsScale:(CGFloat)scale {
    if scale.is_finite() && scale>0.0 {env.objc.borrow_mut::<CALayerHostObject>(this).contents_scale=scale;}
}
- (())dealloc {''')
    path=root/'src/frameworks/core_animation/ca_eagl_layer.rs'
    source=path.read_text(encoding='utf-8')
    start=source.index('- (CGFloat)contentScaleFactor {')
    end=source.index('- (id)initWithLayer:',start)
    source=source[:start]+'''- (CGFloat)contentScaleFactor { msg![env;this contentsScale] }
- (())setContentScaleFactor:(CGFloat)scale { ()=msg![env;this setContentsScale:scale]; }

'''+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(root/'src/frameworks/opengles/eagl.rs',
                 '            let CGSize { width, height } = bounds.size;',
                 '''            let CGSize { width, height } = bounds.size;
            let contents_scale:crate::frameworks::core_graphics::CGFloat=msg![env;drawable contentsScale];
            let contents_scale=if contents_scale.is_finite() && contents_scale>0.0 {contents_scale}else{1.0};
            let (width,height)=(width*contents_scale,height*contents_scale);''')
