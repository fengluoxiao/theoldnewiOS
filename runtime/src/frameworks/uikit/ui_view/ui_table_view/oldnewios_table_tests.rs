/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
use crate::objc::{autorelease, HostObject};
use crate::Environment;
#[derive(Default)]
struct Source {
    ready: bool,
    queries: u32,
}
impl HostObject for Source {}
pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation _OldNewIOSTableSource: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {
        env.objc.alloc_object(this, Box::<Source>::default(), &mut env.mem)
    }
    - (NSInteger)tableView:(id)_table numberOfRowsInSection:(NSInteger)_section {
        let source = env.objc.borrow_mut::<Source>(this);
        source.queries += 1;
        i32::from(source.ready)
    }
    - (id)tableView:(id)_table cellForRowAtIndexPath:(id)_path {
        let cell: id = msg_class![env; UITableViewCell alloc];
        let cell: id = msg![env; cell initWithStyle:0i32 reuseIdentifier:nil];
        let label: id = msg![env; cell textLabel];
        let text = crate::frameworks::foundation::ns_string::get_static_str(env, "Ready");
        () = msg![env; label setText:text];
        autorelease(env, cell)
    }
    @end
};
#[test]
fn oldnewios_table_first_query_waits_for_layout_and_explicit_reload_stays_synchronous() {
    let mut env = Environment::new_without_app(
        Default::default(),
        crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
    )
    .unwrap();
    let env = &mut env;
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let table: id = msg_class![env; UITableView alloc];
    let frame = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 320.0,
            height: 480.0,
        },
    };
    let table: id = msg![env; table initWithFrame:frame style:0i32];
    let source: id = msg_class![env; _OldNewIOSTableSource new];
    () = msg![env; table setDataSource:source];
    () = msg![env; table setFrame:frame];
    assert_eq!(
        env.objc.borrow::<Source>(source).queries,
        0,
        "model need not be ready in setDataSource:"
    );
    env.objc.borrow_mut::<Source>(source).ready = true;
    () = msg![env; table layoutIfNeeded];
    assert_eq!(env.objc.borrow::<Source>(source).queries, 1);
    assert_eq!(
        env.objc.borrow::<UITableViewHostObject>(table).cells.len(),
        1
    );
    () = msg![env; table setNeedsLayout];
    () = msg![env; table layoutIfNeeded];
    assert_eq!(
        env.objc.borrow::<Source>(source).queries,
        1,
        "plain layout must not reload an unchanged source"
    );
    env.objc.borrow_mut::<Source>(source).ready = false;
    () = msg![env; table reloadData];
    assert!(env
        .objc
        .borrow::<UITableViewHostObject>(table)
        .cells
        .is_empty());
    assert_eq!(env.objc.borrow::<Source>(source).queries, 2);
    env.objc.borrow_mut::<Source>(source).ready = true;
    () = msg![env; table setDataSource:source];
    assert_eq!(env.objc.borrow::<Source>(source).queries, 2);
    () = msg![env; table layoutIfNeeded];
    assert_eq!(env.objc.borrow::<Source>(source).queries, 3);
    assert_eq!(
        env.objc.borrow::<UITableViewHostObject>(table).cells.len(),
        1
    );
    () = msg![env; table setDataSource:nil];
    release(env, table);
    release(env, source);
    release(env, pool);
}
