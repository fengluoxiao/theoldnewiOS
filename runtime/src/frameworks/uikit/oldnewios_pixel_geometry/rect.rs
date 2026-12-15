/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! iOS9 pixel expansion, including its upper-edge epsilon and null sentinel.
pub(super) fn integral([x,y,w,h]: [f32;4], scale: f32) -> [f32;4] {
    if x==f32::INFINITY || y==f32::INFINITY {return [x,y,w,h];}
    let left=(x*scale).floor()/scale;
    let top=(y*scale).floor()/scale;
    let upper=|value:f32| {
        let pixel=value*scale;
        let floor=pixel.floor();
        if pixel-floor<f32::EPSILON {floor/scale} else {pixel.ceil()/scale}
    };
    [left,top,upper(x+w)-left,upper(y+h)-top]
}
