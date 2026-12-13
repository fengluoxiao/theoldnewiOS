/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Guest idiom/size/scale traits, never the modern host's physical screen size.
use crate::{
    frameworks::core_graphics::{CGFloat, CGRect},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject,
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
    custom: id,
}
impl Default for Traits {
    fn default() -> Self {
        Self {
            horizontal: 0,
            vertical: 0,
            idiom: -1,
            scale: 0.0,
            custom: nil,
        }
    }
}
impl HostObject for Traits {}
fn make(env: &mut Environment, traits: Traits) -> id {
    retain(env, traits.custom);
    let class = env.objc.get_known_class("UITraitCollection", &mut env.mem);
    let object = env.objc.alloc_object(class, Box::new(traits), &mut env.mem);
    autorelease(env, object)
}
pub(super) fn controller_traits(env: &mut Environment, controller: id) -> id {
    let parent: id = msg![env;controller parentViewController];
    if parent == nil { return resolved(env); }
    let inherited: id = msg![env;parent traitCollection];
    let overrides: id = msg![env;parent overrideTraitCollectionForChildViewController:controller];
    if overrides == nil { return inherited; }
    let values: id = msg_class![env;NSMutableArray array];
    () = msg![env;values addObject:inherited];
    () = msg![env;values addObject:overrides];
    msg_class![env;UITraitCollection traitCollectionWithTraitsFromCollections:values]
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
            custom: nil,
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
    + (id)_emptyTraitCollection{make(env,Traits::default())}
    + (id)_traitCollectionWithValue:(id)value forTraitNamed:(id)name{
        let values:id=msg_class![env;NSMutableDictionary dictionary];
        if value!=nil && name!=nil {()=msg![env;values setObject:value forKey:name];}
        let custom:id=msg![env;values copy];let result=make(env,Traits{custom,..Default::default()});
        release(env,custom);result
    }
    + (id)traitCollectionWithTraitsFromCollections:(id)collections{
        let mut traits=Traits::default();let count:u32=msg![env;collections count];
        let custom:id=msg_class![env;NSMutableDictionary dictionary];
        for index in 0..count{let item:id=msg![env;collections objectAtIndex:index];if item==nil{continue;}
            let h:i32=msg![env;item horizontalSizeClass];let v:i32=msg![env;item verticalSizeClass];let i:i32=msg![env;item userInterfaceIdiom];let s:CGFloat=msg![env;item displayScale];
            if h!=0{traits.horizontal=h;}if v!=0{traits.vertical=v;}if i!=-1{traits.idiom=i;}if s!=0.0{traits.scale=s;}
            let values=env.objc.borrow::<Traits>(item).custom;
            if values!=nil{()=msg![env;custom addEntriesFromDictionary:values];}
        }
        traits.custom=msg![env;custom copy];let result=make(env,traits);release(env,traits.custom);result
    }
    - (i32)horizontalSizeClass{env.objc.borrow::<Traits>(this).horizontal}
    - (i32)verticalSizeClass{env.objc.borrow::<Traits>(this).vertical}
    - (i32)userInterfaceIdiom{env.objc.borrow::<Traits>(this).idiom}
    - (CGFloat)displayScale{env.objc.borrow::<Traits>(this).scale}
    - (id)_valueForTraitNamed:(id)name{let custom=env.objc.borrow::<Traits>(this).custom;msg![env;custom objectForKey:name]}
    - (bool)isEqual:(id)other{
        if this==other{return true;}if other==nil{return false;}
        let class:id=msg_class![env;UITraitCollection class];let valid:bool=msg![env;other isKindOfClass:class];
        if !valid{return false;}let a=*env.objc.borrow::<Traits>(this);let b=*env.objc.borrow::<Traits>(other);
        let equal=a.horizontal==b.horizontal&&a.vertical==b.vertical&&a.idiom==b.idiom&&a.scale==b.scale;
        if !equal{return false;}
        let ac:u32=msg![env;(a.custom) count];let bc:u32=msg![env;(b.custom) count];
        ac==bc&&(ac==0||msg![env;(a.custom) isEqualToDictionary:(b.custom)])
    }
    - (u32)hash{let a=*env.objc.borrow::<Traits>(this);let count:u32=msg![env;(a.custom) count];a.horizontal as u32 ^ (a.vertical as u32).rotate_left(4) ^ (a.idiom as u32).rotate_left(8) ^ a.scale.to_bits() ^ count}
    - (id)copyWithZone:(NSZonePtr)_zone{retain(env,this)}
    - (bool)containsTraitsInCollection:(id)other{
        if other==nil{return false;}let a=*env.objc.borrow::<Traits>(this);
        let h:i32=msg![env;other horizontalSizeClass];let v:i32=msg![env;other verticalSizeClass];let i:i32=msg![env;other userInterfaceIdiom];let s:CGFloat=msg![env;other displayScale];
        if !((h==0||a.horizontal==h)&&(v==0||a.vertical==v)&&(i== -1||a.idiom==i)&&(s==0.0||a.scale==s)){return false;}
        let values=env.objc.borrow::<Traits>(other).custom;let keys:id=msg![env;values allKeys];let count:u32=msg![env;keys count];
        for n in 0..count{let key:id=msg![env;keys objectAtIndex:n];let expected:id=msg![env;values objectForKey:key];let actual:id=msg![env;(a.custom) objectForKey:key];
            if actual==nil||!msg![env;actual isEqual:expected]{return false;}}
        true
    }
    - (())dealloc{let custom=env.objc.borrow::<Traits>(this).custom;release(env,custom);env.objc.dealloc_object(this,&mut env.mem);}
    @end
};
