"""Store attributed button titles by control state and use their actual metrics."""


def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_control/ui_button.rs'
    replace_once(path,'    titles_for_states: HashMap<UIControlState, id>,',
                 '    titles_for_states: HashMap<UIControlState, id>,\n    attributed_titles_for_states: HashMap<UIControlState, id>,')
    replace_once(path,'            titles_for_states: HashMap::new(),',
                 '            titles_for_states: HashMap::new(),\n            attributed_titles_for_states: HashMap::new(),')
    replace_once(path,'    release(env, host.title_label);',
                 '    for value in host.attributed_titles_for_states.into_values() { release(env,value); }\n    release(env, host.title_label);')
    replace_once(path,'    () = msg![env; title_label setTextColor:title_color];',
                 '''    () = msg![env; title_label setTextColor:title_color];
    let attributed:id=msg![env;this currentAttributedTitle];
    if attributed!=nil {()=msg![env;title_label setAttributedText:attributed];}''')
    replace_once(path,'- (id)currentTitle {', '''- (id)currentTitle {
    let attributed:id=msg![env;this currentAttributedTitle];
    if attributed!=nil {return msg![env;attributed string];}''')
    replace_once(path,'''- (id)currentAttributedTitle { nil }
- (())setAttributedTitle:(id)_title forState:(UIControlState)_state {
    log!("UIButton setAttributedTitle:forState: stubbed");
}
- (id)attributedTitleForState:(UIControlState)_state { nil }''','''- (id)currentAttributedTitle {
    let state:UIControlState=msg![env;this state];msg![env;this attributedTitleForState:state]
}
- (())setAttributedTitle:(id)title forState:(UIControlState)state {
    let title:id=msg![env;title copy];
    let values=&mut env.objc.borrow_mut::<UIButtonHostObject>(this).attributed_titles_for_states;
    let old=if title==nil {values.remove(&state)}else{values.insert(state,title)};
    release(env,old.unwrap_or(nil));update(env,this);
}
- (id)attributedTitleForState:(UIControlState)state {
    let host=env.objc.borrow::<UIButtonHostObject>(this);
    host.attributed_titles_for_states.get(&state).or_else(||host.attributed_titles_for_states.get(&UIControlStateNormal)).copied().unwrap_or(nil)
}''')
    path=root/'src/frameworks/uikit/ui_view/ui_control/ui_button/oldnewios_layout.rs'
    replace_once(path,'''    let title: CGSize = if title == nil {''','''    let attributed:id=msg![env;this currentAttributedTitle];
    let title: CGSize = if attributed!=nil {
        msg![env;attributed size]
    } else if title == nil {''')
