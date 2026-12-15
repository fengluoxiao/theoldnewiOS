/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Preserve constraint ownership and use modern UIKit for fitting-size solves.
//! The host solves measurement and installed constraints; guest views retain
//! their identity, layoutSubviews overrides, frames and input dispatch.
use super::*;
use crate::frameworks::uikit::ui_layout_placeholders as constraints;
use plist::{Dictionary,Value};
use std::collections::{HashMap,HashSet};
pub(super) struct State{pub constraints:Vec<id>,pub guides:Vec<id>,pub translates:Option<bool>,pub needs_update:bool,pub measuring:bool,pub hugging:[Option<f32>;2],pub resistance:[Option<f32>;2],report:Option<[u32;4]>,reports:u8}
impl Default for State{fn default()->Self{Self{constraints:Vec::new(),guides:Vec::new(),translates:None,needs_update:true,measuring:false,hugging:[None;2],resistance:[None;2],report:None,reports:0}}}
pub(super) fn direction(env:&mut Environment,view:id)->i32{
    let mut current=view;let mut seen=HashSet::new();while current!=nil&&seen.insert(current){let h=env.objc.borrow::<UIViewHostObject>(current);match h.semantic_content_attribute{4=>return 1,1|2|3=>return 0,_=>current=h.superview}}
    #[cfg(target_os="ios")]
    unsafe{extern "C"{fn oldnewios_layout_direction()->i32;}oldnewios_layout_direction()}
    #[cfg(not(target_os="ios"))]
    {0}
}
pub(super) fn add_guide(env:&mut Environment,view:id,guide:id){
    if guide==nil||env.objc.borrow::<UIViewHostObject>(view).fitting.guides.contains(&guide){return;}
    retain(env,guide);let previous:id=msg![env;guide owningView];if previous!=nil{remove_guide(env,previous,guide);}
    ()=msg![env;guide setOwningView:view];env.objc.borrow_mut::<UIViewHostObject>(view).fitting.guides.push(guide);()=msg![env;view setNeedsLayout];
}
pub(super) fn remove_guide(env:&mut Environment,view:id,guide:id){let values=&mut env.objc.borrow_mut::<UIViewHostObject>(view).fitting.guides;
    if let Some(index)=values.iter().position(|&v|v==guide){values.remove(index);()=msg![env;guide setOwningView:nil];release(env,guide);()=msg![env;view setNeedsLayout];}}
fn item_view(env:&mut Environment,item:id)->id{
    let class=env.objc.get_known_class("UIView",&mut env.mem);let view:bool=msg![env;item isKindOfClass:class];
    if view{item}else if item!=nil&&env.objc.object_has_method_named(&env.mem,item,"owningView"){msg![env;item owningView]}else{nil}
}
fn ancestor(env:&mut Environment,first:id,second:id)->id{
    let mut chain=HashSet::new();let mut current=first;
    while current!=nil&&chain.insert(current){current=env.objc.borrow::<UIViewHostObject>(current).superview;}
    current=second;let mut seen=HashSet::new();
    while current!=nil&&seen.insert(current){if chain.contains(&current){return current;}current=env.objc.borrow::<UIViewHostObject>(current).superview;}
    nil
}
fn owner(env:&mut Environment,constraint:id)->id{
    let first:id=msg![env;constraint firstItem];let mut view=item_view(env,first);let mut seen=HashSet::new();
    while view!=nil&&seen.insert(view){let h=env.objc.borrow::<UIViewHostObject>(view);if h.fitting.constraints.contains(&constraint){return view;}view=h.superview;}
    nil
}
pub(crate) fn add(env:&mut Environment,view:id,constraint:id){
    if constraint==nil||env.objc.borrow::<UIViewHostObject>(view).fitting.constraints.contains(&constraint){return;}
    let previous=owner(env,constraint);if previous!=nil{remove(env,previous,constraint);}
    retain(env,constraint);env.objc.borrow_mut::<UIViewHostObject>(view).fitting.constraints.push(constraint);
    constraints::oldnewios_set_active(env,constraint,true);()=msg![env;view setNeedsLayout];
}
pub(crate) fn remove(env:&mut Environment,view:id,constraint:id){
    let items=&mut env.objc.borrow_mut::<UIViewHostObject>(view).fitting.constraints;
    if let Some(index)=items.iter().position(|&v|v==constraint){items.remove(index);constraints::oldnewios_set_active(env,constraint,false);release(env,constraint);()=msg![env;view setNeedsLayout];}
}
pub(crate) fn activate(env:&mut Environment,constraint:id,active:bool){
    let old=owner(env,constraint);if !active{if old!=nil{remove(env,old,constraint);}else{constraints::oldnewios_set_active(env,constraint,false);}return;}
    if old!=nil{constraints::oldnewios_set_active(env,constraint,true);return;}
    let first:id=msg![env;constraint firstItem];let second:id=msg![env;constraint secondItem];
    let first=item_view(env,first);let second=item_view(env,second);
    let target=if second==nil{first}else{ancestor(env,first,second)};
    if target!=nil{add(env,target,constraint);}else{constraints::oldnewios_set_active(env,constraint,false);log!("[LAYOUT-FITTING] constraint has no owning common ancestor");}
}
pub(super) fn update(env:&mut Environment,view:id){
    retain(env,view);let children=env.objc.borrow::<UIViewHostObject>(view).subviews.clone();
    for &child in &children{retain(env,child);}for child in children{update(env,child);release(env,child);}
    if std::mem::take(&mut env.objc.borrow_mut::<UIViewHostObject>(view).fitting.needs_update){()=msg![env;view updateConstraints];}
    release(env,view);
}
fn array(values:impl IntoIterator<Item=f32>)->Value{Value::Array(values.into_iter().map(|v|Value::Real(v as f64)).collect())}
struct Snapshot{bytes:Vec<u8>,views:Vec<id>,parents:Vec<id>,view_count:usize}
fn snapshot(env:&mut Environment,root:id)->Option<Snapshot>{
    update(env,root);
    let mut views=vec![root];let mut parents=vec![-1i32];let mut indices=HashMap::from([(root,0u32)]);let mut cursor=0;
    while cursor<views.len(){let children=env.objc.borrow::<UIViewHostObject>(views[cursor]).subviews.clone();for child in children{if !indices.contains_key(&child){let index=views.len()as u32;indices.insert(child,index);views.push(child);parents.push(cursor as i32);}}cursor+=1;}
    let view_count=views.len();for index in 0..view_count{let guides=env.objc.borrow::<UIViewHostObject>(views[index]).fitting.guides.clone();for guide in guides{if !indices.contains_key(&guide){indices.insert(guide,views.len()as u32);views.push(guide);parents.push(index as i32);}}}
    for &view in &views{retain(env,view);}
    let mut nodes=Vec::new();let mut records=Vec::new();let mut recorded=HashSet::new();
    for (index,&view) in views.iter().enumerate(){
        if index>=view_count{
            let frame:CGRect=msg![env;view layoutFrame];let mut node=Dictionary::new();node.insert("parent".into(),Value::Integer(parents[index].into()));
            node.insert("frame".into(),array([frame.origin.x,frame.origin.y,frame.size.width,frame.size.height]));node.insert("intrinsic".into(),array([-1.0,-1.0]));
            node.insert("translates".into(),Value::Boolean(false));node.insert("mask".into(),Value::Integer(0i32.into()));node.insert("margins".into(),array([0.0;4]));node.insert("hugging".into(),array([250.0;2]));node.insert("resistance".into(),array([750.0;2]));nodes.push(Value::Dictionary(node));continue;
        }
        let frame:CGRect=msg![env;view frame];let intrinsic:CGSize=msg![env;view intrinsicContentSize];let margins:super::super::ui_geometry::UIEdgeInsets=msg![env;view layoutMargins];
        let h=env.objc.borrow::<UIViewHostObject>(view);let items=h.fitting.constraints.clone();
        let mut node=Dictionary::new();node.insert("parent".into(),Value::Integer(parents[index].into()));
        node.insert("frame".into(),array([frame.origin.x,frame.origin.y,frame.size.width,frame.size.height]));node.insert("intrinsic".into(),array([intrinsic.width,intrinsic.height]));
        node.insert("translates".into(),Value::Boolean(h.fitting.translates.unwrap_or(true)));node.insert("mask".into(),Value::Integer(h.autoresizing_mask.into()));
        node.insert("margins".into(),array([margins.top,margins.left,margins.bottom,margins.right]));
        node.insert("hugging".into(),array(h.fitting.hugging.map(|v|v.unwrap_or(250.0))));node.insert("resistance".into(),array(h.fitting.resistance.map(|v|v.unwrap_or(750.0))));
        let direction:i32=msg![env;view effectiveUserInterfaceLayoutDirection];node.insert("direction".into(),Value::Integer(direction.into()));
        let first=if env.objc.object_has_method_named(&env.mem,view,"firstBaselineOffsetFromTop"){msg![env;view firstBaselineOffsetFromTop]}else{-1.0f32};
        let last=if env.objc.object_has_method_named(&env.mem,view,"lastBaselineOffsetFromBottom"){msg![env;view lastBaselineOffsetFromBottom]}else{-1.0f32};node.insert("baseline".into(),array([first,last]));
        nodes.push(Value::Dictionary(node));
        for &constraint in &items{retain(env,constraint);}
        for constraint in items{
            let record=(||{
            if !recorded.insert(constraint){return None;}
            let active:bool=msg![env;constraint isActive];if !active{return None;}
            let first:id=msg![env;constraint firstItem];let second:id=msg![env;constraint secondItem];
            let &first=indices.get(&first)?;let second=if second==nil{-1}else{*indices.get(&second)? as i32};
            let a:i32=msg![env;constraint firstAttribute];let b:i32=msg![env;constraint secondAttribute];let relation:i32=msg![env;constraint relation];
            let multiplier:f32=msg![env;constraint multiplier];let constant:f32=msg![env;constraint constant];let priority:f32=msg![env;constraint priority];
            Some(array([first as f32,a as f32,relation as f32,second as f32,b as f32,multiplier,constant,priority]))})();
            release(env,constraint);if let Some(record)=record{records.push(record);}
        }
    }
    let mut value=Dictionary::new();value.insert("views".into(),Value::Array(nodes));value.insert("constraints".into(),Value::Array(records));
    let mut bytes=Vec::new();if Value::Dictionary(value).to_writer_binary(&mut bytes).is_err(){for view in views{release(env,view);}return None;}
    let parents=parents.into_iter().map(|i|if i<0{nil}else{views[i as usize]}).collect();Some(Snapshot{bytes,views,parents,view_count})
}
pub(super) fn fitting(env:&mut Environment,this:id,size:CGSize,horizontal:f32,vertical:f32)->CGSize{
    if env.objc.borrow::<UIViewHostObject>(this).fitting.measuring{return CGSize::default();}
    retain(env,this);
    env.objc.borrow_mut::<UIViewHostObject>(this).fitting.measuring=true;
    let payload=snapshot(env,this);
    let mut result=[0.0f32;2];
    #[cfg(target_os="ios")]
    let ok=if let Some(snapshot)=payload.as_ref(){
        let bytes=snapshot.bytes.clone();let mut solve=move||unsafe{extern "C"{fn oldnewios_layout_fitting(data:*const u8,length:usize,w:f32,h:f32,hp:f32,vp:f32,result:*mut f32)->i32;}
            let ok=oldnewios_layout_fitting(bytes.as_ptr(),bytes.len(),size.width,size.height,horizontal,vertical,result.as_mut_ptr())!=0;(ok,result)};
        let value=if env.window.is_some(){env.on_parent_stack_in_coroutine(move|_,_|solve())}else{solve()};result=value.1;value.0
    }else{false};
    #[cfg(not(target_os="ios"))]
    let ok={let _=(&payload,size,horizontal,vertical,&mut result);false};
    if let Some(snapshot)=payload{for view in snapshot.views{release(env,view);}}
    env.objc.borrow_mut::<UIViewHostObject>(this).fitting.measuring=false;
    let key=[size.width.to_bits(),size.height.to_bits(),result[0].to_bits(),result[1].to_bits()];
    let state=&mut env.objc.borrow_mut::<UIViewHostObject>(this).fitting;
    if state.reports<8&&state.report!=Some(key){state.report=Some(key);state.reports+=1;log!("[LAYOUT-FITTING] view={:?} target={:?} result={:?} success={}",this,size,result,ok);}
    release(env,this);
    if !ok{return CGSize::default();}
    CGSize{width:result[0],height:result[1]}
}
pub(super) fn layout(env:&mut Environment,this:id){
    let state=&env.objc.borrow::<UIViewHostObject>(this).fitting;
    if state.measuring||state.constraints.is_empty(){return;}
    retain(env,this);env.objc.borrow_mut::<UIViewHostObject>(this).fitting.measuring=true;
    if let Some(snapshot)=snapshot(env,this){
        let mut frames=vec![0.0f32;snapshot.views.len()*4];
        #[cfg(target_os="ios")]
        let ok={let bytes=snapshot.bytes;let solve=move||unsafe{extern "C"{fn oldnewios_layout_frames(data:*const u8,length:usize,frames:*mut f32,count:usize)->i32;}
            let ok=oldnewios_layout_frames(bytes.as_ptr(),bytes.len(),frames.as_mut_ptr(),frames.len()/4)!=0;(ok,frames)};
            let result=if env.window.is_some(){env.on_parent_stack_in_coroutine(move|_,_|solve())}else{solve()};frames=result.1;result.0};
        #[cfg(not(target_os="ios"))]
        let ok={let _=(&snapshot.bytes,&mut frames);false};
        if ok{for(index,&view)in snapshot.views.iter().enumerate().skip(1){
            let r=&frames[index*4..index*4+4];if !r.iter().all(|v|v.is_finite())||r[2]<0.0||r[3]<0.0{continue;}
            let frame=CGRect{origin:CGPoint{x:r[0],y:r[1]},size:CGSize{width:r[2],height:r[3]}};
            if index>=snapshot.view_count{constraints::oldnewios_set_guide_frame(env,view,frame);continue;}
            let h=env.objc.borrow::<UIViewHostObject>(view);if h.superview!=snapshot.parents[index]||h.fitting.translates.unwrap_or(true){continue;}
            let old:CGRect=msg![env;view frame];if old!=frame{()=msg![env;view setFrame:frame];}
        }}
        for view in snapshot.views{release(env,view);}
    }
    env.objc.borrow_mut::<UIViewHostObject>(this).fitting.measuring=false;release(env,this);
}
pub(super) fn dispose(env:&mut Environment,this:id){let items=std::mem::take(&mut env.objc.borrow_mut::<UIViewHostObject>(this).fitting.constraints);for constraint in items{constraints::oldnewios_set_active(env,constraint,false);release(env,constraint);}let guides=std::mem::take(&mut env.objc.borrow_mut::<UIViewHostObject>(this).fitting.guides);for guide in guides{()=msg![env;guide setOwningView:nil];release(env,guide);}}
