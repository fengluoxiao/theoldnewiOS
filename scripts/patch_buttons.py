"""Fit UIButton to its actual image/title and honor shared content geometry."""
def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_control/ui_button.rs'
    replace_once(path,'type UIButtonType = NSInteger;',
                 'mod oldnewios_layout;\ntype UIButtonType = NSInteger;')
    replace_once(path,'    () = msg![env; title_label setBackgroundColor:bg_color];',
                 '    () = msg![env; title_label setBackgroundColor:bg_color];\n'
                 '    () = msg![env; title_label setFont:nil];')
    replace_once(path,'    let hide_title = image != nil;',
                 '    let hide_title = title == nil;')
    replace_once(path,'    () = msg![env; title_label setHidden:hide_title];',
                 '    () = msg![env; title_label setHidden:hide_title];\n'
                 '    () = msg![env; this setNeedsLayout];')
    start='''    let bounds: CGRect = msg![env; this bounds];

    () = msg![env; title_label setFrame:bounds];
    () = msg![env; background_image_view setFrame:bounds];
    () = msg![env; image_view setFrame:bounds];'''
    replace_once(path,start,'''    let bounds: CGRect = msg![env; this bounds];
    let content: CGRect = msg![env; this contentRectForBounds:bounds];
    let title: CGRect = msg![env; this titleRectForContentRect:content];
    let image: CGRect = msg![env; this imageRectForContentRect:content];
    let background: CGRect = msg![env; this backgroundRectForBounds:bounds];
    () = msg![env; title_label setFrame:title];
    () = msg![env; background_image_view setFrame:background];
    () = msg![env; image_view setFrame:image];''')
    replace_once(path,'''- (CGRect)titleRectForContentRect:(CGRect)content_rect {
    content_rect
}''','''- (CGSize)sizeThatFits:(CGSize)_constraint { oldnewios_layout::fitting(env,this) }
- (CGSize)intrinsicContentSize { oldnewios_layout::fitting(env,this) }
- (CGRect)titleRectForContentRect:(CGRect)content_rect {
    oldnewios_layout::rectangles(env,this,content_rect).1
}''')
    replace_once(path,'''- (CGRect)imageRectForContentRect:(CGRect)_content_rect {
    CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size:   CGSize  { width: 0.0, height: 0.0 },
    }
}''','''- (CGRect)imageRectForContentRect:(CGRect)content_rect {
    oldnewios_layout::rectangles(env,this,content_rect).0
}''')
    replace_once(path,'- (CGRect)contentRectForBounds:(CGRect)bounds { bounds }',
                 '- (CGRect)contentRectForBounds:(CGRect)bounds {\n'
                 '    oldnewios_layout::inset(bounds,env.objc.borrow::<UIButtonHostObject>(this).content_edge_insets)\n}')
