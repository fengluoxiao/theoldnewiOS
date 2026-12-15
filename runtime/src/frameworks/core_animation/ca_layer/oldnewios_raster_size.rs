/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Validate bitmap bounds before conversion to ARM32 allocation sizes.
pub(super) fn dimensions(origin: [f32; 2], size: [f32; 2])
    -> Result<Option<(u32, u32, u32)>, &'static str>
{
    if !origin.into_iter().chain(size).all(f32::is_finite) {
        return Err("non-finite bounds");
    }
    if size.iter().any(|&value| value < 0.0) {return Err("negative extent");}
    let [width, height] = size.map(|value| f64::from(value.round()));
    if width == 0.0 || height == 0.0 {return Ok(None);}
    if width > f64::from(u32::MAX) || height > f64::from(u32::MAX) {
        return Err("extent exceeds ARM32 size");
    }
    let (width, height) = (width as u32, height as u32);
    let row = width.checked_mul(4).ok_or("row byte count overflow")?;
    row.checked_mul(height).ok_or("bitmap byte count overflow")?;
    Ok(Some((width, height, row)))
}
