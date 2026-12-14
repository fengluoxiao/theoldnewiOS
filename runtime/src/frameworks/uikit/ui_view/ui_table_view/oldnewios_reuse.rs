/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Registered cell/header classes, NIBs and reuse pools shared by all tables.
use super::*;
use crate::{
    frameworks::{
        foundation::{ns_array, ns_string},
        uikit::ui_geometry::UIEdgeInsets,
    },
    objc::{autorelease, HostObject},
    Environment,
};
use std::collections::HashMap;
#[derive(Clone, Copy)]
enum Registration {
    Class(id),
    Nib(id),
}
#[derive(Default)]
pub(super) struct State {
    registered: HashMap<(bool, String), Registration>,
    pool: HashMap<(bool, String), Vec<id>>,
    pub(super) section_views: HashMap<(i32, bool), id>,
    pub(super) separator: UIEdgeInsets,
    displayed: HashMap<id,id>,
    displayed_sections:HashMap<(i32,bool),id>,
    reloading: bool,
    display_busy: bool,
    reload_pending: bool,
}
pub(super) fn begin_reload(env:&mut Environment,table:id)->bool {
    let state=&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse;
    if state.reloading||state.display_busy {
        state.reload_pending=true;()=msg![env;table setNeedsLayout];return false;
    }
    state.reloading=true;state.reload_pending=false;true
}
pub(super) fn finish_reload(env:&mut Environment,table:id) {
    env.objc.borrow_mut::<UITableViewHostObject>(table).reuse.reloading=false;
    update_display(env,table);
}
pub(super) fn end_display(env:&mut Environment,table:id,notify:bool) {
    let displayed=std::mem::take(&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse.displayed);
    let delegate=env.objc.borrow::<UITableViewHostObject>(table).table_delegate;retain(env,delegate);
    for(cell,path)in displayed {
        if notify&&delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"tableView:didEndDisplayingCell:forRowAtIndexPath:"){
            ()=msg![env;delegate tableView:table didEndDisplayingCell:cell forRowAtIndexPath:path];
        }
        release(env,cell);release(env,path);
    }
    let sections=std::mem::take(&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse.displayed_sections);
    for((index,header),view)in sections{if notify{section_callback(env,table,delegate,view,index,header,false);}release(env,view);}
    release(env,delegate);
}
fn section_callback(env:&mut Environment,table:id,delegate:id,view:id,index:i32,header:bool,will:bool){
    let selector=match(header,will){(true,true)=>"tableView:willDisplayHeaderView:forSection:",(false,true)=>"tableView:willDisplayFooterView:forSection:",
        (true,false)=>"tableView:didEndDisplayingHeaderView:forSection:",(false,false)=>"tableView:didEndDisplayingFooterView:forSection:"};
    if delegate==nil||!env.objc.object_has_method_named(&env.mem,delegate,selector){return;}
    match(header,will){
        (true,true)=>()=msg![env;delegate tableView:table willDisplayHeaderView:view forSection:index],
        (false,true)=>()=msg![env;delegate tableView:table willDisplayFooterView:view forSection:index],
        (true,false)=>()=msg![env;delegate tableView:table didEndDisplayingHeaderView:view forSection:index],
        (false,false)=>()=msg![env;delegate tableView:table didEndDisplayingFooterView:view forSection:index],
    }
}
pub(crate) fn layout_display(env:&mut Environment,table:id) {
    let s=&env.objc.borrow::<UITableViewHostObject>(table).reuse;
    if s.reload_pending&&!s.reloading&&!s.display_busy{()=msg![env;table reloadData];}
    update_display(env,table);
}
pub(super) fn path_at(env:&mut Environment,table:id,point:CGPoint)->id {
    let h=env.objc.borrow::<UITableViewHostObject>(table);let values:Vec<_>=h.cells.iter().copied().zip(h.cell_index_paths.iter().copied()).collect();
    for(cell,path)in values{let frame:CGRect=msg![env;cell frame];
        if point.x>=frame.origin.x&&point.y>=frame.origin.y&&point.x<frame.origin.x+frame.size.width&&point.y<frame.origin.y+frame.size.height{return path;}}
    nil
}
fn update_display(env:&mut Environment,table:id) {
    let s=&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse;
    if s.reloading||s.display_busy{return;}s.display_busy=true;
    let bounds:CGRect=msg![env;table bounds];
    let h=env.objc.borrow::<UITableViewHostObject>(table);
    let (cells,paths,delegate)=(h.cells.clone(),h.cell_index_paths.clone(),h.table_delegate);
    retain(env,delegate);
    let mut visible=HashMap::new();let mut ancestor=table;let mut hidden=false;
    while ancestor!=nil {
        let h:bool=msg![env;ancestor isHidden];let alpha:f32=msg![env;ancestor alpha];
        if h||alpha<=0.01{hidden=true;break;}ancestor=msg![env;ancestor superview];
    }
    let candidates:Vec<_>=cells.into_iter().zip(paths).collect();
    if !hidden {
        for &(cell,path)in &candidates{
            let frame:CGRect=msg![env;cell frame];
            if frame.size.width>0.0&&frame.size.height>0.0&&frame.origin.y+frame.size.height>bounds.origin.y&&frame.origin.y<bounds.origin.y+bounds.size.height {
                retain(env,cell);retain(env,path);visible.insert(cell,path);
            }
        }
    }
    let old=std::mem::replace(&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse.displayed,visible.clone());
    for(&cell,&path)in &old {
        if !visible.contains_key(&cell)&&delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"tableView:didEndDisplayingCell:forRowAtIndexPath:"){
            ()=msg![env;delegate tableView:table didEndDisplayingCell:cell forRowAtIndexPath:path];
        }
    }
    for(cell,path)in candidates {
        if visible.contains_key(&cell)&&!old.contains_key(&cell)&&delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"tableView:willDisplayCell:forRowAtIndexPath:"){
            ()=msg![env;delegate tableView:table willDisplayCell:cell forRowAtIndexPath:path];
            ()=msg![env;cell setNeedsLayout];
        }
    }
    for(cell,path)in old{release(env,cell);release(env,path);}
    let sections=env.objc.borrow::<UITableViewHostObject>(table).reuse.section_views.clone();
    let mut visible_sections=HashMap::new();
    for(key,view)in sections{
        let frame:CGRect=msg![env;view frame];
        if !hidden&&frame.size.height>0.0&&frame.origin.y+frame.size.height>bounds.origin.y&&frame.origin.y<bounds.origin.y+bounds.size.height{
            retain(env,view);visible_sections.insert(key,view);
        }
    }
    let old=std::mem::replace(&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse.displayed_sections,visible_sections.clone());
    for(&(index,header),&view)in &old{if visible_sections.get(&(index,header))!=Some(&view){section_callback(env,table,delegate,view,index,header,false);}}
    for(&(index,header),&view)in &visible_sections{if old.get(&(index,header))!=Some(&view){section_callback(env,table,delegate,view,index,header,true);}}
    for view in old.into_values(){release(env,view);}
    release(env,delegate);
    let state=&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse;
    state.display_busy=false;let pending=state.reload_pending;
    if pending{()=msg![env;table setNeedsLayout];}
}
fn key(env: &mut Environment, identifier: id, header: bool) -> (bool, String) {
    assert_ne!(identifier, nil, "A reuse identifier is required");
    (
        header,
        ns_string::to_rust_string(env, identifier).into_owned(),
    )
}
pub(super) fn register(
    env: &mut Environment,
    table: id,
    identifier: id,
    value: id,
    nib: bool,
    header: bool,
) {
    let key = key(env, identifier, header);
    if nib {
        retain(env, value);
    }
    let h = env.objc.borrow_mut::<UITableViewHostObject>(table);
    let old = if value == nil {
        h.reuse.registered.remove(&key)
    } else {
        h.reuse.registered.insert(
            key,
            if nib {
                Registration::Nib(value)
            } else {
                Registration::Class(value)
            },
        )
    };
    if let Some(Registration::Nib(n)) = old {
        release(env, n);
    }
}
pub(super) fn identifier(env: &mut Environment, cell: id, value: id) {
    let value: id = msg![env;value copy];
    let old = std::mem::replace(
        &mut env
            .objc
            .borrow_mut::<UITableViewCellHostObject>(cell)
            .reuse_identifier,
        value,
    );
    release(env, old);
}
pub(super) fn dequeue(
    env: &mut Environment,
    table: id,
    identifier: id,
    required: bool,
    header: bool,
) -> id {
    let key = key(env, identifier, header);
    if let Some(cell) = env
        .objc
        .borrow_mut::<UITableViewHostObject>(table)
        .reuse
        .pool
        .get_mut(&key)
        .and_then(Vec::pop)
    {
        () = msg![env;cell prepareForReuse];
        return autorelease(env, cell);
    }
    let registration = env
        .objc
        .borrow::<UITableViewHostObject>(table)
        .reuse
        .registered
        .get(&key)
        .copied();
    let Some(registration) = registration else {
        assert!(
            !required,
            "dequeueReusableCellWithIdentifier:forIndexPath: requires a registered class or NIB"
        );
        return nil;
    };
    let object = match registration {
        Registration::Class(class) => {
            let value: id = msg![env;class alloc];
            if header {
                msg![env;value initWithReuseIdentifier:identifier]
            } else {
                msg![env;value initWithStyle:0i32 reuseIdentifier:identifier]
            }
        }
        Registration::Nib(nib) => {
            let objects: id = msg![env;nib instantiateWithOwner:nil options:nil];
            let base = env.objc.get_known_class(
                if header {
                    "UITableViewHeaderFooterView"
                } else {
                    "UITableViewCell"
                },
                &mut env.mem,
            );
            let count: u32 = msg![env;objects count];
            let mut object = nil;
            for i in 0..count {
                let candidate: id = msg![env;objects objectAtIndex:i];
                let valid: bool = msg![env;candidate isKindOfClass:base];
                if valid {
                    object = retain(env, candidate);
                    break;
                }
            }
            assert_ne!(object, nil, "Registered NIB has no matching reusable view");
            object
        }
    };
    if header {
        let copied: id = msg![env;identifier copy];
        let old = std::mem::replace(
            &mut env.objc.borrow_mut::<Header>(object).identifier,
            copied,
        );
        release(env, old);
    } else {
        self::identifier(env, object, identifier);
    }
    autorelease(env, object)
}
pub(super) fn recycle(env: &mut Environment, table: id, cell: id) {
    let identifier: id = msg![env;cell reuseIdentifier];
    if identifier == nil {
        return;
    }
    let key = key(env, identifier, false);
    retain(env, cell);
    env.objc
        .borrow_mut::<UITableViewHostObject>(table)
        .reuse
        .pool
        .entry(key)
        .or_default()
        .push(cell);
}
pub(super) fn remove_from_pool(env: &mut Environment, table: id, cell: id) {
    // Data sources may return a retained old cell without dequeuing it.
    let mut removed = 0;
    for pool in env
        .objc
        .borrow_mut::<UITableViewHostObject>(table)
        .reuse
        .pool
        .values_mut()
    {
        let before = pool.len();
        pool.retain(|v| *v != cell);
        removed += before - pool.len();
    }
    for _ in 0..removed {
        release(env, cell);
    }
}
pub(super) fn clear_sections(env: &mut Environment, table: id) {
    let views = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UITableViewHostObject>(table)
            .reuse
            .section_views,
    );
    for (_, view) in views {
        () = msg![env;view removeFromSuperview];
        let class = env
            .objc
            .get_known_class("UITableViewHeaderFooterView", &mut env.mem);
        let reusable: bool = msg![env;view isKindOfClass:class];
        if reusable {
            let identifier: id = msg![env;view reuseIdentifier];
            if identifier != nil {
                let k = key(env, identifier, true);
                retain(env, view);
                env.objc
                    .borrow_mut::<UITableViewHostObject>(table)
                    .reuse
                    .pool
                    .entry(k)
                    .or_default()
                    .push(view);
            }
        }
        release(env, view);
    }
}
pub(super) fn cleanup(env: &mut Environment, table: id) {
    end_display(env,table,false);
    let state = std::mem::take(&mut env.objc.borrow_mut::<UITableViewHostObject>(table).reuse);
    for registration in state.registered.into_values() {
        if let Registration::Nib(n) = registration {
            release(env, n);
        }
    }
    for value in state.pool.into_values().flatten() {
        release(env, value);
    }
    for value in state.section_views.into_values() {
        release(env, value);
    }
}
pub(super) fn visible(env: &mut Environment, table: id, paths: bool) -> id {
    let bounds: CGRect = msg![env;table bounds];
    let h = env.objc.borrow::<UITableViewHostObject>(table);
    let candidates: Vec<_> = if paths {
        h.cells
            .iter()
            .copied()
            .zip(h.cell_index_paths.iter().copied())
            .collect()
    } else {
        h.reuse
            .section_views
            .values()
            .copied()
            .map(|v| (v, v))
            .collect()
    };
    let mut values = Vec::new();
    for (view, value) in candidates {
        let f: CGRect = msg![env;view frame];
        if f.origin.y + f.size.height > bounds.origin.y
            && f.origin.y < bounds.origin.y + bounds.size.height
        {
            values.push(value);
        }
    }
    let array = ns_array::from_vec(env, values);
    autorelease(env, array)
}
pub(super) fn section(
    env: &mut Environment,
    table: id,
    index: i32,
    header: bool,
    width: f32,
    y: f32,
) -> f32 {
    let h = env.objc.borrow::<UITableViewHostObject>(table);
    let (delegate, source, default_height) = (
        h.table_delegate,
        h.data_source,
        if header {
            h.section_header_height
        } else {
            h.section_footer_height
        },
    );
    let selector = if header {
        "tableView:viewForHeaderInSection:"
    } else {
        "tableView:viewForFooterInSection:"
    };
    let mut view = if delegate != nil
        && env
            .objc
            .object_has_method_named(&env.mem, delegate, selector)
    {
        if header {
            msg![env;delegate tableView:table viewForHeaderInSection:index]
        } else {
            msg![env;delegate tableView:table viewForFooterInSection:index]
        }
    } else {
        nil
    };
    let mut owned = false;
    if view == nil {
        let selector = if header {
            "tableView:titleForHeaderInSection:"
        } else {
            "tableView:titleForFooterInSection:"
        };
        let title: id =
            if source != nil && env.objc.object_has_method_named(&env.mem, source, selector) {
                if header {
                    msg![env;source tableView:table titleForHeaderInSection:index]
                } else {
                    msg![env;source tableView:table titleForFooterInSection:index]
                }
            } else {
                nil
            };
        if title != nil {
            view = msg_class![env;UITableViewHeaderFooterView alloc];
            view = msg![env;view initWithReuseIdentifier:nil];
            owned = true;
            let label: id = msg![env;view textLabel];
            () = msg![env;label setText:title];
        }
    }
    if view == nil {
        return 0.0;
    }
    let selector = if header {
        "tableView:heightForHeaderInSection:"
    } else {
        "tableView:heightForFooterInSection:"
    };
    let requested: f32 = if delegate != nil
        && env
            .objc
            .object_has_method_named(&env.mem, delegate, selector)
    {
        if header {
            msg![env;delegate tableView:table heightForHeaderInSection:index]
        } else {
            msg![env;delegate tableView:table heightForFooterInSection:index]
        }
    } else {
        default_height
    };
    let height = if requested.is_finite() && requested >= 0.0 {
        requested
    } else if requested == -1.0 {
        // UITableViewAutomaticDimension asks the supplied view to measure itself.
        let fit:CGSize=msg![env;view sizeThatFits:(CGSize{width,height:f32::MAX})];
        if fit.height.is_finite() {fit.height.max(0.0)}else{0.0}
    } else {
        22.0
    };
    () = msg![env;view setFrame:(make_rect(0.0,y,width,height))];
    () = msg![env;table addSubview:view];
    retain(env, view);
    env.objc
        .borrow_mut::<UITableViewHostObject>(table)
        .reuse
        .section_views
        .insert((index, header), view);
    if owned {
        release(env, view);
    }
    height
}
#[derive(Default)]
struct Header {
    superclass: ui_view::UIViewHostObject,
    identifier: id,
    content: id,
    text: id,
    detail: id,
    background: id,
    floating: bool,
    max_title_width: f32,
}
impl_HostObject_with_superclass!(Header);
fn header_text_size(env:&mut Environment,this:id,width:f32)->CGSize {
    let h=env.objc.borrow::<Header>(this);
    let(text,detail,limit)=(h.text,h.detail,h.max_title_width);
    let width=if limit>0.0 {width.min(limit)}else{width}.max(0.0);
    let constraint=CGSize{width,height:f32::MAX};
    let a:CGSize=if text!=nil {msg![env;text sizeThatFits:constraint]}else{CGSize::default()};
    let b:CGSize=if detail!=nil {msg![env;detail sizeThatFits:constraint]}else{CGSize::default()};
    CGSize{width:a.width.max(b.width).min(width),height:a.height.max(0.0)+b.height.max(0.0)}
}
fn header_fit(env:&mut Environment,this:id,size:CGSize,strip:bool)->CGSize {
    let width=if size.width.is_finite()&&size.width>0.0 {size.width}else{0.0};
    let text=header_text_size(env,this,(width-30.0).max(0.0));
    CGSize{width,height:if text.height>0.0 {(text.height+if strip{0.0}else{12.0}).ceil().max(22.0)}else{22.0}}
}
fn header_label(env: &mut Environment, this: id, detail: bool) -> id {
    let h = env.objc.borrow::<Header>(this);
    let existing = if detail { h.detail } else { h.text };
    let content = h.content;
    if existing != nil {
        return existing;
    }
    let value: id = msg_class![env;UILabel new];
    () = msg![env;content addSubview:value];
    let h = env.objc.borrow_mut::<Header>(this);
    if detail {
        h.detail = value
    } else {
        h.text = value
    };
    () = msg![env;this setNeedsLayout];
    value
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation UITableViewHeaderFooterView:UIView
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Header>::default(),&mut env.mem)}
- (id)initWithReuseIdentifier:(id)identifier {
    let frame=CGRect::default();let this:id=msg_super![env;this initWithFrame:frame];
    let identifier:id=msg![env;identifier copy];
    let content:id=msg_class![env;UIView new];()=msg![env;this addSubview:content];
    let h=env.objc.borrow_mut::<Header>(this);h.identifier=identifier;h.content=content;this
}
- (id)reuseIdentifier {env.objc.borrow::<Header>(this).identifier}
- (id)contentView {env.objc.borrow::<Header>(this).content}
- (id)textLabel {header_label(env,this,false)}
- (id)detailTextLabel {header_label(env,this,true)}
- (bool)floating {env.objc.borrow::<Header>(this).floating}
- (())setFloating:(bool)value {
    let h=env.objc.borrow_mut::<Header>(this);if h.floating==value{return;}h.floating=value;
    ()=msg![env;this setNeedsLayout];
}
- (f32)maxTitleWidth {env.objc.borrow::<Header>(this).max_title_width}
- (())setMaxTitleWidth:(f32)value {env.objc.borrow_mut::<Header>(this).max_title_width=value;()=msg![env;this setNeedsLayout];}
- (CGSize)_textSizeForWidth:(f32)width {header_text_size(env,this,width)}
- (CGSize)sizeThatFits:(CGSize)size {header_fit(env,this,size,false)}
- (CGSize)_sizeThatFits:(CGSize)size stripPaddingForAbuttingView:(bool)strip isTopHeader:(bool)_top {header_fit(env,this,size,strip)}
- (CGSize)systemLayoutSizeFittingSize:(CGSize)size withHorizontalFittingPriority:(f32)horizontal verticalFittingPriority:(f32)vertical {
    let mut fit:CGSize=msg![env;this sizeThatFits:size];
    if horizontal>=1000.0 {fit.width=size.width;}if vertical>=1000.0 {fit.height=size.height;}fit
}
- (())prepareForReuse {}
- (id)backgroundView {env.objc.borrow::<Header>(this).background}
- (())setBackgroundView:(id)view {
    retain(env,view);let old=std::mem::replace(&mut env.objc.borrow_mut::<Header>(this).background,view);
    if old!=nil{()=msg![env;old removeFromSuperview];}release(env,old);
    if view!=nil{()=msg![env;this insertSubview:view atIndex:0i32];}()=msg![env;this setNeedsLayout];
}
- (())layoutSubviews {
    ()=msg_super![env;this layoutSubviews];let bounds:CGRect=msg![env;this bounds];
    let h=env.objc.borrow::<Header>(this);let(content,text,detail,background)=(h.content,h.text,h.detail,h.background);
    ()=msg![env;content setFrame:bounds];if background!=nil{()=msg![env;background setFrame:bounds];}
    let width=(bounds.size.width-30.0).max(0.0);let height=bounds.size.height;
    let measured=header_text_size(env,this,width);
    let top=((height-measured.height)/2.0).max(0.0);
    let text_size:CGSize=if text!=nil {msg![env;text sizeThatFits:(CGSize{width,height:f32::MAX})]}else{CGSize::default()};
    let text_height=text_size.height.min((height-top).max(0.0));
    if text!=nil{()=msg![env;text setFrame:(make_rect(15.0,top,width,text_height))];}
    if detail!=nil{()=msg![env;detail setFrame:(make_rect(15.0,top+text_height,width,(height-top-text_height).max(0.0)))];}
}
- (())dealloc {
    let h=env.objc.borrow::<Header>(this);let values=[h.identifier,h.content,h.text,h.detail,h.background];
    for value in values{release(env,value);}()=msg_super![env;this dealloc];
}
@end
};
