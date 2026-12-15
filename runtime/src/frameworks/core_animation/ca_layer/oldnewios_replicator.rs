/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Spatial replication of the actual sublayer tree; no replacement UIKit views.
use super::*;
mod instances;
pub(crate) use instances::placements;

#[derive(Clone)]
pub(crate) struct Properties {
    pub count:i32,
    pub transform:CATransform3D,
}
impl Default for Properties {
    fn default()->Self {Self{count:1,transform:CATransform3DIdentity}}
}
pub(crate) const CLASSES:ClassExports=objc_classes! {
(env,this,_cmd);
@implementation CAReplicatorLayer:CALayer
- (i32)instanceCount {env.objc.borrow::<CALayerHostObject>(this).replication.count}
- (())setInstanceCount:(i32)value {env.objc.borrow_mut::<CALayerHostObject>(this).replication.count=value;}
- (CATransform3D)instanceTransform {env.objc.borrow::<CALayerHostObject>(this).replication.transform}
- (())setInstanceTransform:(CATransform3D)value {env.objc.borrow_mut::<CALayerHostObject>(this).replication.transform=value;}
@end
};
