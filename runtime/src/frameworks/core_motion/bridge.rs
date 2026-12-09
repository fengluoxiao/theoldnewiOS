/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
pub(super) fn sync(env: &Environment, this: id) {
    let h = env.objc.borrow::<CMMotionManagerHostObject>(this);
    let mut mask = 0;
    let mut interval: f64 = 60.0;
    for (active, bit, rate) in [
        (h.accelerometer_active, 1, h.accelerometer_update_interval),
        (h.gyro_active, 2, h.gyro_update_interval),
        (h.device_motion_active, 4, h.device_motion_update_interval),
    ] {
        if active {
            mask |= bit;
            interval = interval.min(rate);
        }
    }
    native::request(u64::from(this.to_bits()), mask, interval);
}
pub(super) fn data(env: &mut Environment, this: id, kind: u32) -> id {
    let h = env.objc.borrow::<CMMotionManagerHostObject>(this);
    let active = match kind {
        0 => h.accelerometer_active,
        1 => h.gyro_active,
        _ => h.device_motion_active,
    };
    if !active {
        return nil;
    }
    let sample = native::snapshot();
    data_from_sample(env, kind, sample)
}
pub(super) fn data_from_sample(env: &mut Environment, kind: u32, sample: native::Sample) -> id {
    if sample.flags & (1 << (8 + kind)) == 0 {
        return nil;
    }
    let v = sample.values;
    let data: id = match kind {
        0 => {
            let data: id = msg_class![env; CMAccelerometerData new];
            *env.objc.borrow_mut::<CMAccelerometerDataHostObject>(data) =
                CMAccelerometerDataHostObject {
                    acceleration: CMAcceleration {
                        x: v[1],
                        y: v[2],
                        z: v[3],
                    },
                    timestamp: v[0],
                };
            data
        }
        1 => {
            let data: id = msg_class![env; CMGyroData new];
            *env.objc.borrow_mut::<CMGyroDataHostObject>(data) = CMGyroDataHostObject {
                rotation_rate: CMRotationRate {
                    x: v[5],
                    y: v[6],
                    z: v[7],
                },
                timestamp: v[4],
            };
            data
        }
        _ => {
            let data: id = msg_class![env; CMDeviceMotion new];
            *env.objc.borrow_mut::<CMDeviceMotionHostObject>(data) = CMDeviceMotionHostObject {
                gravity: CMAcceleration {
                    x: v[9],
                    y: v[10],
                    z: v[11],
                },
                user_acceleration: CMAcceleration {
                    x: v[12],
                    y: v[13],
                    z: v[14],
                },
                rotation_rate: CMRotationRate {
                    x: v[15],
                    y: v[16],
                    z: v[17],
                },
                timestamp: v[8],
                native_attitude: Some(v[18..34].try_into().unwrap()),
            };
            data
        }
    };
    autorelease(env, data)
}
#[derive(Clone, Copy, Debug)]
#[repr(C, packed)]
pub(super) struct CMQuaternion {
    pub values: [f64; 4],
}
unsafe impl crate::mem::SafeRead for CMQuaternion {}
impl_GuestRet_for_large_struct!(CMQuaternion);
#[derive(Clone, Copy, Debug)]
#[repr(C, packed)]
pub(super) struct CMRotationMatrix {
    pub values: [f64; 9],
}
unsafe impl crate::mem::SafeRead for CMRotationMatrix {}
impl_GuestRet_for_large_struct!(CMRotationMatrix);
pub(super) fn attitude_values(env: &Environment, this: id) -> [f64; 16] {
    env.objc
        .borrow::<CMAttitudeHostObject>(this)
        .native_attitude
        .unwrap_or([
            0., 0., 0., 0., 0., 0., 1., 1., 0., 0., 0., 1., 0., 0., 0., 1.,
        ])
}
