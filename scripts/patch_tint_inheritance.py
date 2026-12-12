"""Preserve UIKit view tint inheritance through controls and navigation bars."""


def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_view.rs'
    replace_once(path,'''    () = msg![env;this tintColorDidChange];
    () = msg![env;this setNeedsDisplay];''','''    oldnewios_tint::changed(env,this);''')
    # addSubview's hierarchy is fully installed before sending notifications.
    text=path.read_text(encoding='utf-8')
    a=text.index('- (())addSubview:(id)view {')
    b=text.index('\n- (',a+1)
    part=text[a:b]
    needle='        oldnewios_layout::invalidate(env, this);'
    assert part.count(needle)==1
    part=part.replace(needle,needle+'\n        oldnewios_tint::changed(env,view);')
    text=text[:a]+part+text[b:]
    for signature in ['atIndex:(NSInteger)index','belowSubview:(id)sibling','aboveSubview:(id)sibling']:
        a=text.index('- (())insertSubview:(id)view '+signature+' {')
        b=text.index('\n- (',a+1)
        part=text[a:b]
        end=part.rfind('\n}')
        assert end!=-1
        part=part[:end]+'\n    oldnewios_tint::changed(env,view);'+part[end:]
        text=text[:a]+part+text[b:]
    text+='\nmod oldnewios_tint;\n'
    path.write_text(text,encoding='utf-8',newline='\n')
    for filename,host in [
        ('ui_view/ui_control/ui_button.rs','UIButtonHostObject'),
        ('ui_navigation_bar.rs','UINavigationBarHostObject'),
    ]:
        path=root/'src/frameworks/uikit'/filename
        replace_once(path,f'    env.objc.borrow::<{host}>(this).tint_color\n}}',f'''    let color=env.objc.borrow::<{host}>(this).tint_color;
    if color==nil {{msg_super![env;this tintColor]}}else{{color}}
}}''')
        replace_once(path,f'''    release(env, old);
    retain(env, color);
    env.objc.borrow_mut::<{host}>(this).tint_color = color;''',f'''    retain(env, color);
    env.objc.borrow_mut::<{host}>(this).tint_color = color;
    release(env, old);
    ()=msg_super![env;this setTintColor:color];''')
