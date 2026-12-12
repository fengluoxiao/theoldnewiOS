"""Keep control image geometry current when clients query it during layout."""


def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_image_view.rs'
    replace_once(path,'- (id)initWithFrame:(CGRect)frame {','''- (CGSize)sizeThatFits:(CGSize)_constraint {
    let image=env.objc.borrow::<UIImageViewHostObject>(this).image;
    if image==nil {CGSize::default()}else{msg![env;image size]}
}
- (CGSize)intrinsicContentSize {
    let image=env.objc.borrow::<UIImageViewHostObject>(this).image;
    if image==nil {CGSize{width:-1.0,height:-1.0}}else{msg![env;image size]}
}
- (id)initWithFrame:(CGRect)frame {''')
    path=root/'src/frameworks/uikit/ui_view/ui_control/ui_button.rs'
    replace_once(path,'- (id)imageView             { env.objc.borrow::<UIButtonHostObject>(this).image_view }',
                 '''- (id)imageView {
    ()=msg![env;this layoutIfNeeded];
    env.objc.borrow::<UIButtonHostObject>(this).image_view
}''')
