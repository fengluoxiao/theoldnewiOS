// CI-only ABI and transport tests. Does not supply a replacement BaseBoard
// or count as original UIKit launch, layout, private settings or rendering.
struct CISeed {occlusions:id}
impl HostObject for CISeed {}
const CI_LAYOUT:GuestLayout=GuestLayout{size:52,ivars:&[
    GuestIvar{name:"_ciMarker",encoding:"I",offset:48,size:4,alignment:2},
]};
pub(super) const CI_CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation _OldNewiOSSceneSeed: NSObject
- (CGRect)frame {CGRect{origin:CGPoint{x:3.0,y:4.0},size:crate::frameworks::core_graphics::CGSize{width:320.0,height:480.0}}}
- (f32)level {-17.25}
- (i32)interfaceOrientation {4}
- (bool)isBackgrounded {true}
- (id)ignoreOcclusionReasons {nil}
- (id)occlusions {env.objc.require_host_object::<CISeed>(this).occlusions}
- (id)otherSettings {nil}
- (id)transientLocalSettings {nil}
- (f32)preferredLevel {1.75}
- (i32)preferredInterfaceOrientation {3}
- (id)preferredSceneHostIdentifier {ns_string::get_static_str(env,"CIHostIdentity")}
- (())dealloc {let list=env.objc.require_host_object::<CISeed>(this).occlusions;release(env,list);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation _OldNewiOSSceneChild: FBSSceneSettings
@guest_layout CI_LAYOUT;
@end
};
pub(crate) fn ci_scene_settings(env:&mut Environment){
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let list:id=msg_class![env;NSMutableArray new];
    let rect=CGRect{origin:CGPoint{x:0.0,y:0.0},size:crate::frameworks::core_graphics::CGSize{width:1.0,height:1.0}};
    let value:id=msg_class![env;NSValue valueWithCGRect:rect];()=msg![env;list addObject:value];
    let class=env.objc.get_known_class("_OldNewiOSSceneSeed",&mut env.mem);
    let seed=env.objc.alloc_object(class,Box::new(CISeed{occlusions:list}),&mut env.mem);
    let settings:id=msg_class![env;_OldNewiOSSceneChild alloc];
    env.mem.write(field::<u32>(settings,48),0xacf13579);
    let settings:id=msg![env;settings initWithSettings:seed];
    assert_eq!(env.mem.read(field::<u32>(settings,48)),0xacf13579,"Base initializer overwrote a compiled child field");
    let frame:CGRect=msg![env;settings frame];assert_eq!((frame.origin.x,frame.origin.y,frame.size.width,frame.size.height),(3.0,4.0,320.0,480.0));
    let bounds:CGRect=msg![env;settings bounds];assert_eq!((bounds.origin.x,bounds.origin.y,bounds.size.width,bounds.size.height),(0.0,0.0,320.0,480.0));
    assert_eq!(env.mem.read(field::<f32>(settings,20)),-17.25);
    assert_eq!(env.mem.read(field::<i32>(settings,24)),4);assert_eq!(env.mem.read(field::<u8>(settings,28)),1);
    ()=msg![env;list removeAllObjects];
    let copied:id=msg![env;settings occlusions];let count:u32=msg![env;copied count];assert_eq!(count,1,"Source mutation replaced the immutable occlusion snapshot");
    let occluded:bool=msg![env;settings isOccluded];assert!(occluded);
    assert_eq!(env.mem.read(field::<u8>(settings,29)),1);assert_eq!(env.mem.read(field::<u8>(settings,30)),1);
    let same:id=msg![env;settings copy];assert_eq!(same,settings);release(env,same);
    let mutable:id=msg![env;settings mutableCopy];
    ()=msg![env;mutable setOcclusions:nil];
    assert_eq!(env.mem.read(field::<u8>(mutable,30)),0);
    let occluded:bool=msg![env;mutable isOccluded];assert!(!occluded);
    ()=msg![env;mutable setLevel:10.5f32];()=msg![env;mutable setInterfaceOrientation:3i32];()=msg![env;mutable setBackgrounded:false];
    let unchanged:f32=msg![env;settings level];assert_eq!(unchanged,-17.25);
    let reasons:id=msg![env;mutable ignoreOcclusionReasons];let reason=ns_string::get_static_str(env,"CIReason");()=msg![env;reasons addObject:reason];
    let ignoring:bool=msg![env;mutable isIgnoringOcclusions];assert!(ignoring);
    let client:id=msg_class![env;FBSSceneClientSettings alloc];let client:id=msg![env;client initWithSettings:seed];
    assert_eq!(env.mem.read(field::<f32>(client,4)),1.75);assert_eq!(env.mem.read(field::<i32>(client,8)),3);
    let host:id=msg![env;client preferredSceneHostIdentifier];assert_eq!(ns_string::to_rust_string(env,host),"CIHostIdentity");
    let mutable_client:id=msg![env;client mutableCopy];
    ()=msg![env;mutable_client setPreferredLevel:3.5f32];()=msg![env;mutable_client setPreferredInterfaceOrientation:4i32];
    let level:f32=msg![env;client preferredLevel];assert_eq!(level,1.75);
    let identity=ns_string::get_static_str(env,"DifferentHost");()=msg![env;mutable_client setPreferredSceneHostIdentifier:identity];
    assert!(!native_scene::occluded(&[]));
    assert!(!native_scene::occluded(&[[0.0,0.0,0.25,0.25]]));
    assert!(native_scene::occluded(&[[0.0,0.0,0.1,0.1],[0.9,0.9,0.1,0.1]]),"Preserve original bounding union semantics even for disjoint rectangles");
    for value in [mutable_client,client,mutable,settings,seed,pool]{release(env,value);}
    eprintln!("[CI-SCENE-SETTINGS-TEST] compiled child fields, CGRect ARM32 returns, isolated collection copies, scalar client settings and native normalized occlusion passed; original BaseBoard/equality/hash/app launch untested");
}
