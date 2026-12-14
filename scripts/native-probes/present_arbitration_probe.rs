//! Test shared direct/composition eligibility with actual UIKit layers.
use crate::{Environment,objc::{id,msg,msg_class,nil,release},frameworks::{
    core_graphics::{CGRect,CGPoint,CGSize},core_animation::ca_eagl_layer::find_fullscreen_eagl_layer,
    foundation::ns_string::get_static_str}};
pub(crate) fn run(env: &mut Environment) {
    crate::frameworks::core_animation::ci_bitmap_alpha(env);
    let previous=(env.options.ios_es2_direct_present,env.options.force_composition);
    env.options.ios_es2_direct_present=true;env.options.force_composition=false;
    let screen:id=msg_class![env;UIScreen mainScreen];
    let rect:CGRect=msg![env;screen bounds];
    let window:id=msg_class![env;UIWindow alloc];let window:id=msg![env;window initWithFrame:rect];
    let view:id=msg_class![env;GLKView alloc];let view:id=msg![env;view initWithFrame:rect];
    ()=msg![env;window addSubview:view];()=msg![env;window setHidden:false];
    let layer:id=msg![env;view layer];()=msg![env;layer setOpaque:true];
    let overlay:id=msg_class![env;UIView alloc];let overlay:id=msg![env;overlay initWithFrame:rect];
    ()=msg![env;window addSubview:overlay];
    crate::frameworks::uikit::ui_view::oldnewios_layout::flush(env);
    assert_eq!(find_fullscreen_eagl_layer(env),layer,"empty transparent sibling must not force a competing swap");
    let frames=crate::host_frame_count();
    assert!(crate::frameworks::core_animation::recomposite_if_necessary(env,true).is_none());
    assert_eq!(crate::host_frame_count(),frames,"compositor must not swap over a direct GL frame");
    let label:id=msg_class![env;UILabel alloc];
    let label:id=msg![env;label initWithFrame:(CGRect{origin:CGPoint{x:8.,y:8.},size:CGSize{width:180.,height:32.}})];
    let text=get_static_str(env,"Player text");()=msg![env;label setText:text];
    ()=msg![env;overlay addSubview:label];
    assert_eq!(find_fullscreen_eagl_layer(env),nil,"real text above GL requires composition");
    ()=msg![env;label setHidden:true];
    assert_eq!(find_fullscreen_eagl_layer(env),layer,"removing visible overlay restores direct eligibility");
    env.options.force_composition=true;
    assert_eq!(find_fullscreen_eagl_layer(env),nil);
    env.options.ios_es2_direct_present=previous.0;env.options.force_composition=previous.1;
    ()=msg![env;window setHidden:true];
    release(env,label);release(env,overlay);release(env,view);release(env,window);
    eprintln!("[CI-PRESENT-ARBITRATION-TEST] native iOS27 transparent siblings, real text overlays, forced composition and absence of competing compositor swaps passed");
}
