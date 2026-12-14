/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Common scrolling, tap selection and delegate delivery for UIKit list views.
use super::*;
use crate::{objc::{ObjC,autorelease,retain,release},Environment};
use std::collections::HashMap;
#[derive(Clone,Copy)]
struct Tracking { start:CGPoint, offset:CGPoint, moved:bool, last:CGPoint, time:std::time::Instant, velocity:CGPoint }
#[derive(Default)]
pub(crate) struct State {
    touches:HashMap<id,Tracking>,
    dragging:Option<id>,
    selected:Vec<id>,
    pub(crate) selection_disabled:bool,
    pub(crate) multiple:bool,
}
fn supports(env:&Environment,object:id,selector:&str)->bool {
    object!=nil&&env.objc.object_has_method_named(&env.mem,object,selector)
}
fn table(env:&mut Environment,view:id)->bool {
    let class=env.objc.get_known_class("UITableView",&mut env.mem);
    env.objc.class_is_subclass_of(ObjC::read_isa(view,&env.mem),class)
}
fn list(env:&mut Environment,view:id)->bool {
    if table(env,view){return true;}
    let class=env.objc.get_known_class("UICollectionView",&mut env.mem);
    env.objc.class_is_subclass_of(ObjC::read_isa(view,&env.mem),class)
}
fn equivalent(env:&mut Environment,a:id,b:id)->bool {a==b||(a!=nil&&b!=nil&&msg![env;a isEqual:b])}
pub(crate) fn selected(env:&mut Environment,view:id)->id {
    let values=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.selected.clone();
    for &value in &values{retain(env,value);}
    let array=crate::frameworks::foundation::ns_array::from_vec(env,values);autorelease(env,array)
}
pub(crate) fn select(env:&mut Environment,view:id,path:id,value:bool,notify:bool)->bool {
    if path==nil{return false;}
    let delegate:id=msg![env;view delegate];retain(env,delegate);
    let is_table=table(env,view);let mut target=path;
    if notify {
        if is_table {
            if value&&supports(env,delegate,"tableView:willSelectRowAtIndexPath:"){target=msg![env;delegate tableView:view willSelectRowAtIndexPath:path];}
            if !value&&supports(env,delegate,"tableView:willDeselectRowAtIndexPath:"){target=msg![env;delegate tableView:view willDeselectRowAtIndexPath:path];}
        }else{
            let allowed:bool=if value&&supports(env,delegate,"collectionView:shouldSelectItemAtIndexPath:"){
                msg![env;delegate collectionView:view shouldSelectItemAtIndexPath:path]
            }else if !value&&supports(env,delegate,"collectionView:shouldDeselectItemAtIndexPath:"){
                msg![env;delegate collectionView:view shouldDeselectItemAtIndexPath:path]
            }else{true};
            if !allowed{release(env,delegate);return false;}
        }
    }
    if target==nil{release(env,delegate);return false;}retain(env,target);
    let old=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.selected.clone();
    for &item in &old{retain(env,item);}
    let multiple:bool=msg![env;view allowsMultipleSelection];
    if value&&!multiple {
        for &item in &old {
            if !equivalent(env,item,target)&&!select(env,view,item,false,notify){
                for &item in &old{release(env,item);}release(env,target);release(env,delegate);return false;
            }
        }
    }
    let values=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.selected.clone();
    let index=values.iter().position(|&item|equivalent(env,item,target));
    if value&&index.is_none(){retain(env,target);env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.selected.push(target);}
    else if !value {
        if let Some(index)=index{let removed=env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.selected.remove(index);release(env,removed);}
    }
    let cell:id=if is_table{msg![env;view cellForRowAtIndexPath:target]}else{msg![env;view cellForItemAtIndexPath:target]};
    if cell!=nil{()=msg![env;cell setSelected:value];}
    if notify {
        if is_table&&value&&supports(env,delegate,"tableView:didSelectRowAtIndexPath:"){()=msg![env;delegate tableView:view didSelectRowAtIndexPath:target];}
        if is_table&&!value&&supports(env,delegate,"tableView:didDeselectRowAtIndexPath:"){()=msg![env;delegate tableView:view didDeselectRowAtIndexPath:target];}
        if !is_table&&value&&supports(env,delegate,"collectionView:didSelectItemAtIndexPath:"){()=msg![env;delegate collectionView:view didSelectItemAtIndexPath:target];}
        if !is_table&&!value&&supports(env,delegate,"collectionView:didDeselectItemAtIndexPath:"){()=msg![env;delegate collectionView:view didDeselectItemAtIndexPath:target];}
    }
    for item in old{release(env,item);}release(env,target);release(env,delegate);true
}
pub(crate) fn clear_selection(env:&mut Environment,view:id){
    let paths=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.selected.clone();
    for &path in &paths{retain(env,path);}
    for path in paths{select(env,view,path,false,false);release(env,path);}
}
pub(crate) fn dispose(env:&mut Environment,view:id){
    let paths=std::mem::take(&mut env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.selected);
    for path in paths{release(env,path);}
}
pub(crate) fn tracking(env:&Environment,view:id)->bool{!env.objc.borrow::<UIScrollViewHostObject>(view).interaction.touches.is_empty()}
pub(crate) fn dragging(env:&Environment,view:id)->bool{env.objc.borrow::<UIScrollViewHostObject>(view).interaction.dragging.is_some()}
pub(crate) fn touches(env:&mut Environment,view:id,touches:id,phase:u8){
    let all:id=msg![env;touches allObjects];let count:u32=msg![env;all count];
    for index in 0..count {
        let touch:id=msg![env;all objectAtIndex:index];let point:CGPoint=msg![env;touch locationInView:nil];
        if phase==0 {
            let offset:CGPoint=msg![env;view contentOffset];
            env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.touches.insert(touch,Tracking{start:point,offset,moved:false,last:point,time:std::time::Instant::now(),velocity:CGPoint::default()});continue;
        }
        let track=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.touches.get(&touch).copied();
        let Some(mut track)=track else{continue;};
        let dx=point.x-track.start.x;let dy=point.y-track.start.y;
        track.moved|=dx*dx+dy*dy>100.0;
        if phase==1 {
            let milliseconds=track.time.elapsed().as_secs_f32()*1000.0;
            if milliseconds>0.0{track.velocity=CGPoint{x:(track.last.x-point.x)/milliseconds,y:(track.last.y-point.y)/milliseconds};}
            track.last=point;track.time=std::time::Instant::now();
        }
        env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.touches.insert(touch,track);
        let delegate:id=msg![env;view delegate];retain(env,delegate);
        let bounds:CGRect=msg![env;view bounds];let size:CGSize=msg![env;view contentSize];
        let public:UIEdgeInsets=msg![env;view contentInset];
        let extra:UIEdgeInsets=msg![env;view _contentScrollInset];
        let inset=UIEdgeInsets{
            top:public.top+extra.top, left:public.left+extra.left,
            bottom:public.bottom+extra.bottom, right:public.right+extra.right,
        };
        let enabled:bool=msg![env;view scrollEnabled];
        let x_axis=size.width+inset.left+inset.right>bounds.size.width;
        let y_axis=size.height+inset.top+inset.bottom>bounds.size.height;
        if phase==1&&track.moved&&enabled&&(x_axis||y_axis) {
            if !dragging(env,view){
                env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.dragging=Some(touch);
                if supports(env,delegate,"scrollViewWillBeginDragging:"){()=msg![env;delegate scrollViewWillBeginDragging:view];}
            }
            if env.objc.borrow::<UIScrollViewHostObject>(view).interaction.dragging==Some(touch){
                let min_x=-inset.left;let min_y=-inset.top;
                let offset=CGPoint{x:if x_axis{(track.offset.x-dx).clamp(min_x,(size.width+inset.right-bounds.size.width).max(min_x))}else{track.offset.x},
                    y:if y_axis{(track.offset.y-dy).clamp(min_y,(size.height+inset.bottom-bounds.size.height).max(min_y))}else{track.offset.y}};
                ()=msg![env;view setContentOffset:offset];
            }
        }
        if phase>=2 {
            let dragged=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.dragging==Some(touch);
            env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.touches.remove(&touch);
            if dragged {
                if phase==2&&supports(env,delegate,"scrollViewWillEndDragging:withVelocity:targetContentOffset:") {
                    let offset:CGPoint=msg![env;view contentOffset];let target=env.mem.alloc_and_write(offset);
                    let velocity=if track.time.elapsed().as_millis()<150{track.velocity}else{CGPoint::default()};
                    ()=msg![env;delegate scrollViewWillEndDragging:view withVelocity:velocity targetContentOffset:target];
                    let offset:CGPoint=env.mem.read(target);env.mem.free(target.cast());
                    if offset.x.is_finite()&&offset.y.is_finite(){()=msg![env;view setContentOffset:offset];}
                }
                env.objc.borrow_mut::<UIScrollViewHostObject>(view).interaction.dragging=None;
                if supports(env,delegate,"scrollViewDidEndDragging:willDecelerate:"){()=msg![env;delegate scrollViewDidEndDragging:view willDecelerate:false];}
            }else if phase==2&&!track.moved&&list(env,view){
                let allowed:bool=msg![env;view allowsSelection];
                if allowed {
                    let point:CGPoint=msg![env;touch locationInView:view];
                    let path:id=if table(env,view){msg![env;view indexPathForRowAtPoint:point]}else{msg![env;view indexPathForItemAtPoint:point]};
                    let multiple:bool=msg![env;view allowsMultipleSelection];
                    let selected=env.objc.borrow::<UIScrollViewHostObject>(view).interaction.selected.clone();
                    let existing=selected.into_iter().any(|p|equivalent(env,p,path));
                    select(env,view,path,!(multiple&&existing),true);
                }
            }
        }
        release(env,delegate);
    }
}
