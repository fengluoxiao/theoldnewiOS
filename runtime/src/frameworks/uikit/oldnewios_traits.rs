/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Guest idiom/size/scale traits, never the modern host's physical screen size.
use crate::{
    frameworks::core_graphics::{CGFloat, CGRect},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, retain, ClassExports, HostObject,
        NSZonePtr,
    },
    Environment,
};
#[derive(Clone, Copy)]
struct Traits {
    horizontal: i32,
    vertical: i32,
    idiom: i32,
    scale: CGFloat,
}
impl Default for Traits {
    fn default() -> Self {
        Self {
            horizontal: 0,
            vertical: 0,
            idiom: -1,
            scale: 0.0,
        }
    }
}
impl HostObject for Traits {}
fn make(env: &mut Environment, traits: Traits) -> id {
    let class = env.objc.get_known_class("UITraitCollection", &mut env.mem);
    let object = env.objc.alloc_object(class, Box::new(traits), &mut env.mem);
    autorelease(env, object)
}
pub(crate) fn resolved(env: &mut Environment) -> id {
    let screen: id = msg_class![env;UIScreen mainScreen];
    let bounds: CGRect = msg![env;screen bounds];
    let scale: CGFloat = msg![env;screen scale];
    let device: id = msg_class![env;UIDevice currentDevice];
    let idiom: i32 = msg![env;device userInterfaceIdiom];
    make(
        env,
        Traits {
            horizontal: if idiom == 1 { 2 } else { 1 },
            vertical: if idiom != 1 && bounds.size.width > bounds.size.height {
                1
            } else {
                2
            },
            idiom,
            scale,
        },
    )
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation UITraitCollection:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Traits>::default(),&mut env.mem)}
    + (id)traitCollectionWithHorizontalSizeClass:(i32)value{make(env,Traits{horizontal:value,..Default::default()})}
    + (id)traitCollectionWithVerticalSizeClass:(i32)value{make(env,Traits{vertical:value,..Default::default()})}
    + (id)traitCollectionWithUserInterfaceIdiom:(i32)value{make(env,Traits{idiom:value,..Default::default()})}
    + (id)traitCollectionWithDisplayScale:(CGFloat)value{make(env,Traits{scale:value,..Default::default()})}
    + (id)traitCollectionWithTraitsFromCollections:(id)collections{
        let mut traits=Traits::default();let count:u32=msg![env;collections count];
        for index in 0..count{let item:id=msg![env;collections objectAtIndex:index];if item==nil{continue;}
            let h:i32=msg![env;item horizontalSizeClass];let v:i32=msg![env;item verticalSizeClass];let i:i32=msg![env;item userInterfaceIdiom];let s:CGFloat=msg![env;item displayScale];
            if h!=0{traits.horizontal=h;}if v!=0{traits.vertical=v;}if i!=-1{traits.idiom=i;}if s!=0.0{traits.scale=s;}
        }make(env,traits)
    }
    - (i32)horizontalSizeClass{env.objc.borrow::<Traits>(this).horizontal}
    - (i32)verticalSizeClass{env.objc.borrow::<Traits>(this).vertical}
    - (i32)userInterfaceIdiom{env.objc.borrow::<Traits>(this).idiom}
    - (CGFloat)displayScale{env.objc.borrow::<Traits>(this).scale}
    - (id)copyWithZone:(NSZonePtr)_zone{retain(env,this)}
    - (bool)containsTraitsInCollection:(id)other{
        if other==nil{return false;}let a=*env.objc.borrow::<Traits>(this);
        let h:i32=msg![env;other horizontalSizeClass];let v:i32=msg![env;other verticalSizeClass];let i:i32=msg![env;other userInterfaceIdiom];let s:CGFloat=msg![env;other displayScale];
        (h==0||a.horizontal==h)&&(v==0||a.vertical==v)&&(i== -1||a.idiom==i)&&(s==0.0||a.scale==s)
    }
    @end
};
