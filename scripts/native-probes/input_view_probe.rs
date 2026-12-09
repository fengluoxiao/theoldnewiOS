// CI-only: use real guest controls and SDL's native keyboard bridge.
pub(crate) fn ci_verify_input_view(env: &mut Environment) {
    use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
    let pool:id=msg_class![env; NSAutoreleasePool new];
    let rect=CGRect { origin:CGPoint {x:0.0,y:0.0}, size:CGSize {width:320.0,height:480.0} };
    let window:id=msg_class![env; UIWindow alloc];
    let window:id=msg![env; window initWithFrame:rect];
    ()=msg![env; window setHidden:false];
    let field:id=msg_class![env; UITextField alloc];
    let field:id=msg![env; field initWithFrame:rect];
    ()=msg![env; window addSubview:field];
    let empty=CGRect { origin:CGPoint {x:0.0,y:0.0}, size:CGSize {width:0.0,height:0.0} };
    let custom:id=msg_class![env; UIView alloc];
    let custom:id=msg![env; custom initWithFrame:empty];
    ()=msg![env; field setInputView:custom];
    let focused:bool=msg![env; field becomeFirstResponder];
    assert!(focused);
    assert_eq!(unsafe {sdl2_sys::SDL_IsTextInputActive() as u32},0,"empty custom input view must suppress native IME");
    let text=ns_string::get_static_str(env,"Player");
    ()=msg![env; field insertText:text];
    let actual:id=msg![env; field text];
    assert_eq!(ns_string::to_rust_string(env,actual),"Player");
    ()=msg![env; field setInputView:nil];
    let focused:bool=msg![env; field becomeFirstResponder];
    assert!(focused);
    assert_ne!(unsafe {sdl2_sys::SDL_IsTextInputActive() as u32},0,"ordinary text fields must retain native IME");
    ()=msg![env; field setInputView:custom];
    let focused:bool=msg![env; field becomeFirstResponder];
    assert!(focused);
    assert_eq!(unsafe {sdl2_sys::SDL_IsTextInputActive() as u32},0);
    let resigned:bool=msg![env; field resignFirstResponder];
    assert!(resigned);
    ()=msg![env; window setHidden:true];
    release(env,custom);release(env,field);release(env,window);release(env,pool);
    eprintln!("[CI-INPUT-VIEW-TEST] native iOS27 empty custom inputView suppresses SDL keyboard while ordinary fields keep native IME and guest editing passed");
}
