/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! UIPickerView model, delegate ABI, visible rows and ordinary touch selection.
use super::UIViewHostObject;
use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
use crate::frameworks::foundation::{ns_string, NSInteger, NSUInteger};
use crate::frameworks::uikit::ui_text_input::responds;
use crate::objc::{
    id, impl_HostObject_with_superclass, msg, msg_class, msg_super, nil, objc_classes, release,
    retain, ClassExports, NSZonePtr,
};
use crate::Environment;

#[derive(Clone, Copy)]
struct Drag {
    touch: id,
    component: u32,
    row: i32,
    start: CGPoint,
}
#[derive(Default)]
struct UIPickerViewHostObject {
    superclass: UIViewHostObject,
    delegate: id,
    data_source: id,
    shows_selection_indicator: bool,
    selected: Vec<i32>,
    rendered: Vec<(u32, i32, id)>,
    dirty: bool,
    bounds: [u32; 4],
    drag: Option<Drag>,
}
impl_HostObject_with_superclass!(UIPickerViewHostObject);

fn invalidate(env: &mut Environment, this: id) {
    env.objc.borrow_mut::<UIPickerViewHostObject>(this).dirty = true;
    () = msg![env;this setNeedsLayout];
    () = msg![env;this setNeedsDisplay];
}
fn natural_height() -> f32 {
    #[cfg(target_os = "ios")]
    {
        extern "C" {
            fn oldnewios_picker_natural_height() -> f32;
        }
        let height = unsafe { oldnewios_picker_natural_height() };
        if height.is_finite() && height > 0.0 {
            return height;
        }
    }
    // UIKit calls on background threads are unsupported. Retain a nonzero
    // legacy fallback without accessing native UIKit on a worker thread.
    216.0
}
fn fitting_size(env: &mut Environment, this: id, requested: CGSize) -> CGSize {
    let frame: CGRect = msg![env;this frame];
    CGSize {
        width: if requested.width.is_finite() && requested.width > 0.0 {
            requested.width
        } else if frame.size.width > 0.0 {
            frame.size.width
        } else {
            320.0
        },
        height: natural_height(),
    }
}
fn row_count(env: &mut Environment, this: id, component: u32) -> i32 {
    let source = env.objc.borrow::<UIPickerViewHostObject>(this).data_source;
    if !responds(env, source, "pickerView:numberOfRowsInComponent:") {
        return 0;
    }
    let rows: i32 = msg![env;source pickerView:this numberOfRowsInComponent:component];
    rows.max(0)
}
fn reload(env: &mut Environment, this: id) {
    let source = env.objc.borrow::<UIPickerViewHostObject>(this).data_source;
    let count: i32 = if responds(env, source, "numberOfComponentsInPickerView:") {
        msg![env;source numberOfComponentsInPickerView:this]
    } else {
        0
    };
    let old = env
        .objc
        .borrow::<UIPickerViewHostObject>(this)
        .selected
        .clone();
    let mut selected = Vec::new();
    if selected.try_reserve_exact(count.max(0) as usize).is_err() {
        return;
    }
    for component in 0..count.max(0) as u32 {
        let n = row_count(env, this, component);
        selected.push(if n == 0 {
            -1
        } else {
            old.get(component as usize)
                .copied()
                .unwrap_or(0)
                .clamp(0, n - 1)
        });
    }
    env.objc.borrow_mut::<UIPickerViewHostObject>(this).selected = selected;
    invalidate(env, this);
}
fn row_size(env: &mut Environment, this: id, component: u32) -> CGSize {
    let count = env
        .objc
        .borrow::<UIPickerViewHostObject>(this)
        .selected
        .len();
    let bounds: CGRect = msg![env;this bounds];
    let delegate = env.objc.borrow::<UIPickerViewHostObject>(this).delegate;
    let mut width = if count > 0 {
        bounds.size.width / count as f32
    } else {
        bounds.size.width
    };
    if responds(env, delegate, "pickerView:widthForComponent:") {
        let candidate: f32 = msg![env;delegate pickerView:this widthForComponent:component];
        if candidate.is_finite() && candidate > 0.0 {
            width = candidate;
        }
    }
    let mut height = 32.0;
    if responds(env, delegate, "pickerView:rowHeightForComponent:") {
        let candidate: f32 = msg![env;delegate pickerView:this rowHeightForComponent:component];
        if candidate.is_finite() && candidate > 0.0 {
            height = candidate;
        }
    }
    CGSize { width, height }
}
fn select(env: &mut Environment, this: id, row: i32, component: u32, notify: bool) {
    if component as usize
        >= env
            .objc
            .borrow::<UIPickerViewHostObject>(this)
            .selected
            .len()
    {
        return;
    }
    if row < 0 || row >= row_count(env, this, component) {
        return;
    }
    let old = env.objc.borrow::<UIPickerViewHostObject>(this).selected[component as usize];
    env.objc.borrow_mut::<UIPickerViewHostObject>(this).selected[component as usize] = row;
    invalidate(env, this);
    if notify && old != row {
        let delegate = env.objc.borrow::<UIPickerViewHostObject>(this).delegate;
        if responds(env, delegate, "pickerView:didSelectRow:inComponent:") {
            () = msg![env;delegate pickerView:this didSelectRow:row inComponent:component];
        }
    }
}
fn layout(env: &mut Environment, this: id) {
    let bounds: CGRect = msg![env;this bounds];
    let signature = [
        bounds.origin.x.to_bits(),
        bounds.origin.y.to_bits(),
        bounds.size.width.to_bits(),
        bounds.size.height.to_bits(),
    ];
    let host = env.objc.borrow_mut::<UIPickerViewHostObject>(this);
    if !host.dirty && host.bounds == signature {
        return;
    }
    host.dirty = false;
    host.bounds = signature;
    let selected = host.selected.clone();
    let old = std::mem::take(&mut host.rendered);
    let delegate = host.delegate;
    let indicator = host.shows_selection_indicator;
    for (_, _, view) in old {
        () = msg![env;view removeFromSuperview];
    }
    if bounds.size.width <= 0.0 || bounds.size.height <= 0.0 {
        return;
    }
    let mut x = bounds.origin.x;
    for (component, current) in selected.into_iter().enumerate() {
        let component = component as u32;
        let n = row_count(env, this, component);
        let size = row_size(env, this, component);
        let half = (bounds.size.height / size.height / 2.0).ceil() as i32;
        let start = current.saturating_sub(half).max(0);
        let end = current.saturating_add(half).min(n - 1);
        for row in start..=end {
            let frame = CGRect {
                origin: CGPoint {
                    x,
                    y: bounds.origin.y
                        + (bounds.size.height - size.height) * 0.5
                        + (row - current) as f32 * size.height,
                },
                size,
            };
            let mut view = nil;
            if responds(
                env,
                delegate,
                "pickerView:viewForRow:forComponent:reusingView:",
            ) {
                view = msg![env;delegate pickerView:this viewForRow:row forComponent:component reusingView:nil];
            }
            let owned = view == nil;
            if owned {
                let label: id = msg_class![env;UILabel alloc];
                view = msg![env;label initWithFrame:frame];
                let title: id = if responds(
                    env,
                    delegate,
                    "pickerView:attributedTitleForRow:forComponent:",
                ) {
                    let attributed: id = msg![env;delegate pickerView:this attributedTitleForRow:row forComponent:component];
                    if attributed == nil {
                        nil
                    } else {
                        msg![env;attributed string]
                    }
                } else if responds(env, delegate, "pickerView:titleForRow:forComponent:") {
                    msg![env;delegate pickerView:this titleForRow:row forComponent:component]
                } else {
                    ns_string::get_static_str(env, "")
                };
                () = msg![env;view setText:title];
                () = msg![env;view setTextAlignment:1i32];
                let font: id = msg_class![env;UIFont systemFontOfSize:(size.height*0.6)];
                () = msg![env;view setFont:font];
                let color: id = msg_class![env;UIColor blackColor];
                () = msg![env;view setTextColor:color];
                if row == current && indicator {
                    let shade: id = msg_class![env;UIColor colorWithWhite:0.88f32 alpha:1.0f32];
                    () = msg![env;view setBackgroundColor:shade];
                }
            } else {
                () = msg![env;view setFrame:frame];
            }
            () = msg![env;view setUserInteractionEnabled:false];
            () = msg![env;this addSubview:view];
            env.objc
                .borrow_mut::<UIPickerViewHostObject>(this)
                .rendered
                .push((component, row, view));
            if owned {
                release(env, view);
            }
        }
        x += size.width;
    }
}
fn component_at(env: &mut Environment, this: id, point: CGPoint) -> Option<u32> {
    let bounds: CGRect = msg![env;this bounds];
    let mut x = bounds.origin.x;
    let count = env
        .objc
        .borrow::<UIPickerViewHostObject>(this)
        .selected
        .len();
    for component in 0..count as u32 {
        let width = row_size(env, this, component).width;
        if point.x >= x && point.x < x + width {
            return Some(component);
        }
        x += width;
    }
    None
}
fn touch(env: &mut Environment, this: id, touches: id, begin: bool, end: bool) {
    let item: id = msg![env;touches anyObject];
    if item == nil {
        return;
    }
    let point: CGPoint = msg![env;item locationInView:this];
    if begin {
        if let Some(component) = component_at(env, this, point) {
            let row = env.objc.borrow::<UIPickerViewHostObject>(this).selected[component as usize];
            env.objc.borrow_mut::<UIPickerViewHostObject>(this).drag = Some(Drag {
                touch: item,
                component,
                row,
                start: point,
            });
        }
        return;
    }
    let Some(drag) = env.objc.borrow::<UIPickerViewHostObject>(this).drag else {
        return;
    };
    if drag.touch != item {
        return;
    }
    let n = row_count(env, this, drag.component);
    if n == 0 {
        return;
    }
    let height = row_size(env, this, drag.component).height;
    let delta = point.y - drag.start.y;
    let mut row = drag
        .row
        .saturating_sub((delta / height).round() as i32)
        .clamp(0, n - 1);
    if end && delta.abs() < 5.0 {
        let bounds: CGRect = msg![env;this bounds];
        row = drag
            .row
            .saturating_add(
                ((point.y - bounds.origin.y - bounds.size.height * 0.5) / height).round() as i32,
            )
            .clamp(0, n - 1);
    }
    // Keep the original row until the wheel settles, so notification compares
    // against the gesture's initial selection rather than a preview update.
    if end {
        env.objc.borrow_mut::<UIPickerViewHostObject>(this).drag = None;
        select(env, this, row, drag.component, true);
    }
}

pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation UIPickerView: UIView
+ (id)allocWithZone:(NSZonePtr)_zone {
    let host=Box::new(UIPickerViewHostObject {dirty:true,..Default::default()});
    env.objc.alloc_object(this,host,&mut env.mem)
}
- (id)initWithFrame:(CGRect)frame {
    // UIKit supplies its standard wheel size for CGRectZero. Callers often
    // read that height before positioning a picker beneath another control.
    let frame=CGRect {
        origin:frame.origin,
        size:CGSize {
            width:if frame.size.width>0.0 {frame.size.width}else{320.0},
            height:if frame.size.height>0.0 {frame.size.height}else{natural_height()},
        },
    };
    let this:id=msg_super![env;this initWithFrame:frame];
    ()=msg![env;this setClipsToBounds:true];
    let color:id=msg_class![env;UIColor whiteColor];()=msg![env;this setBackgroundColor:color];
    this
}
- (CGSize)sizeThatFits:(CGSize)size {fitting_size(env,this,size)}
- (CGSize)intrinsicContentSize {fitting_size(env,this,CGSize::default())}
- (())dealloc {
    let host=env.objc.borrow::<UIPickerViewHostObject>(this);
    let (delegate,source)=(host.delegate,host.data_source);
    release(env,delegate);release(env,source);msg_super![env;this dealloc]
}
- (id)delegate {env.objc.borrow::<UIPickerViewHostObject>(this).delegate}
- (())setDelegate:(id)value {
    retain(env,value);let old=env.objc.borrow::<UIPickerViewHostObject>(this).delegate;
    env.objc.borrow_mut::<UIPickerViewHostObject>(this).delegate=value;release(env,old);invalidate(env,this);
}
- (id)dataSource {env.objc.borrow::<UIPickerViewHostObject>(this).data_source}
- (())setDataSource:(id)value {
    retain(env,value);let old=env.objc.borrow::<UIPickerViewHostObject>(this).data_source;
    env.objc.borrow_mut::<UIPickerViewHostObject>(this).data_source=value;release(env,old);reload(env,this);
}
- (bool)showsSelectionIndicator {env.objc.borrow::<UIPickerViewHostObject>(this).shows_selection_indicator}
- (())setShowsSelectionIndicator:(bool)value {env.objc.borrow_mut::<UIPickerViewHostObject>(this).shows_selection_indicator=value;invalidate(env,this);}
- (NSUInteger)numberOfComponents {env.objc.borrow::<UIPickerViewHostObject>(this).selected.len() as u32}
- (NSUInteger)numberOfRowsInComponent:(NSUInteger)component {row_count(env,this,component) as u32}
- (CGSize)rowSizeForComponent:(NSUInteger)component {row_size(env,this,component)}
- (NSInteger)selectedRowInComponent:(NSUInteger)component {env.objc.borrow::<UIPickerViewHostObject>(this).selected.get(component as usize).copied().unwrap_or(-1)}
- (())selectRow:(NSInteger)row inComponent:(NSUInteger)component animated:(bool)_animated {select(env,this,row,component,false);}
- (id)viewForRow:(NSInteger)row forComponent:(NSUInteger)component {
    layout(env,this);
    env.objc.borrow::<UIPickerViewHostObject>(this).rendered.iter().find(|(c,r,_)|*c==component && *r==row).map(|(_,_,view)|*view).unwrap_or(nil)
}
- (())reloadAllComponents {reload(env,this);}
- (())reloadComponent:(NSUInteger)_component {reload(env,this);}
- (())layoutSubviews {layout(env,this);}
- (())touchesBegan:(id)touches withEvent:(id)_event {touch(env,this,touches,true,false);}
- (())touchesMoved:(id)touches withEvent:(id)_event {touch(env,this,touches,false,false);}
- (())touchesEnded:(id)touches withEvent:(id)_event {touch(env,this,touches,false,true);}
- (())touchesCancelled:(id)_touches withEvent:(id)_event {env.objc.borrow_mut::<UIPickerViewHostObject>(this).drag=None;}
@end
};
