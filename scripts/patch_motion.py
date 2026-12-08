"""Use native Core Motion snapshots for legacy accelerometer and motion APIs."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_motion.rs'
    replace_once(path, 'pub(crate) mod native;',
                 'pub(crate) mod native;\nmod bridge;\nuse bridge::{CMQuaternion, CMRotationMatrix};')
    replace_once(path, '    /// Gravity component of acceleration',
                 '    native_attitude: Option<[f64; 16]>,\n    /// Gravity component of acceleration')
    replace_once(path, '    attitude: CMAttitude,',
                 '    attitude: CMAttitude,\n    native_attitude: Option<[f64; 16]>,')
    replace_once(path, '    let host_object = Box::new(CMDeviceMotionHostObject {',
                 '    let host_object = Box::new(CMDeviceMotionHostObject {\n        native_attitude: None,')
    for name, bit in [('Accelerometer',1),('Gyro',2),('DeviceMotion',4)]:
        replace_once(path, f'- (bool)is{name}Available {{',
                     f'- (bool)is{name}Available {{\n    if cfg!(target_os="ios") {{ return native::snapshot().flags & {bit} != 0; }}')
    for getter, kind in [('accelerometerData',0),('gyroData',1),('deviceMotion',2)]:
        replace_once(path, f'- (id){getter} {{',
                     f'- (id){getter} {{\n    if cfg!(target_os="ios") {{ return bridge::data(env,this,{kind}); }}')
    # Every start, stop and interval update re-evaluates this manager's request.
    # Other managers and the legacy accelerometer remain independently owned.
    source = path.read_text(encoding='utf-8')
    for field in ['accelerometer_active','gyro_active','device_motion_active']:
        for value in ['true','false']:
            before=f'    env.objc.borrow_mut::<CMMotionManagerHostObject>(this).{field} = {value};'
            assert before in source
            source=source.replace(before,before+'\n    bridge::sync(env,this);')
    before='        if interval <= 0.0 { 1.0 / 100.0 } else { interval };'
    assert source.count(before)==3
    source=source.replace(before,before+'\n    bridge::sync(env,this);')
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path, '''// =========================================================================
// Availability checks''', '''- (())dealloc {
    native::request(u64::from(this.to_bits()),0,1.0);
    env.objc.dealloc_object(this,&mut env.mem)
}

// =========================================================================
// Availability checks''')
    replace_once(path, '- (id)attitude {', '''- (id)attitude {
    if let Some(values) = env.objc.borrow::<CMDeviceMotionHostObject>(this).native_attitude {
        let attitude: id = msg_class![env; CMAttitude new];
        let host = env.objc.borrow_mut::<CMAttitudeHostObject>(attitude);
        host.attitude = CMAttitude { roll:values[0],pitch:values[1],yaw:values[2] };
        host.native_attitude = Some(values);
        return autorelease(env,attitude);
    }
''')
    replace_once(path, '''- (f64)yaw {
    env.objc.borrow::<CMAttitudeHostObject>(this).attitude.yaw
}''', '''- (f64)yaw {
    env.objc.borrow::<CMAttitudeHostObject>(this).attitude.yaw
}
- (CMQuaternion)quaternion {
    CMQuaternion { values: bridge::attitude_values(env,this)[3..7].try_into().unwrap() }
}
- (CMRotationMatrix)rotationMatrix {
    CMRotationMatrix { values: bridge::attitude_values(env,this)[7..16].try_into().unwrap() }
}''')
    path = root / 'src/frameworks/uikit/ui_accelerometer.rs'
    replace_once(path, '- (())setDelegate:(id)delegate {', '''- (())setDelegate:(id)delegate {
    let interval=env.framework_state.uikit.ui_accelerometer.update_interval.unwrap_or(DEFAULT_UPDATE_INTERVAL);
    crate::frameworks::core_motion::native::request(1,if delegate==nil {0} else {1},interval);
    env.framework_state.uikit.ui_accelerometer.due_by=None;
''')
    replace_once(path, '    env.framework_state.uikit.ui_accelerometer.update_interval = Some(interval);',
                 '    env.framework_state.uikit.ui_accelerometer.update_interval = Some(interval);\n'
                 '    if env.framework_state.uikit.ui_accelerometer.delegate.is_some() {\n'
                 '        crate::frameworks::core_motion::native::request(1,1,interval);\n    }')
    replace_once(path, '    let (x, y, z) = env.window().get_acceleration(&env.options);', '''    let native_sample=crate::frameworks::core_motion::native::snapshot();
    if cfg!(target_os="ios") && native_sample.flags & (1<<8)==0 {
        release(env,pool);
        return env.framework_state.uikit.ui_accelerometer.due_by;
    }
    let (x,y,z)=if cfg!(target_os="ios") {
        (native_sample.values[1],native_sample.values[2],native_sample.values[3])
    } else {
        let (x,y,z)=env.window().get_acceleration(&env.options);(x as f64,y as f64,z as f64)
    };''')
    replace_once(path, '    let timestamp: NSTimeInterval = {',
                 '    let timestamp: NSTimeInterval = if cfg!(target_os="ios") { native_sample.values[0] } else {')
    # Environment also uses new_fake during unwinding. Reset only the real one.
    path=root/'src/environment.rs'
    replace_once(path, '''    fn drop(&mut self) {
        if self.objc.is_null() {''', '''    fn drop(&mut self) {
        if !self.objc.is_null() { crate::frameworks::core_motion::native::reset(); }
        if self.objc.is_null() {''')
