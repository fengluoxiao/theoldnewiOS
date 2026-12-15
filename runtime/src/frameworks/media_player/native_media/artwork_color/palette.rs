/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Contrast selection over the host's measured sRGB artwork color.
#[derive(Debug,Clone,Copy)]
pub struct Palette{pub background:[f32;3],pub primary:[f32;3],pub secondary:[f32;3]}
pub fn luminance(rgb:[f32;3])->f32{
    let linear=rgb.map(|v|if v<=0.04045{v/12.92}else{((v+0.055)/1.055).powf(2.4)});
    linear[0]*0.2126+linear[1]*0.7152+linear[2]*0.0722
}
pub fn contrast(a:[f32;3],b:[f32;3])->f32{let(a,b)=(luminance(a),luminance(b));(a.max(b)+0.05)/(a.min(b)+0.05)}
pub fn select(rgb:[f32;3])->Palette{
    let background=rgb.map(|v|if v.is_finite(){v.clamp(0.0,1.0)}else{0.0});
    let primary=if contrast(background,[0.0;3])>=contrast(background,[1.0;3]){[0.0;3]}else{[1.0;3]};
    let mix=|weight:f32|std::array::from_fn(|i|background[i]*(1.0-weight)+primary[i]*weight);
    let(mut low,mut high)=(0.0,1.0);
    for _ in 0..18{let mid=(low+high)*0.5;if contrast(background,mix(mid))>=4.5{high=mid}else{low=mid}}
    Palette{background,primary,secondary:mix(high)}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn reference_contrast(){assert!((contrast([0.0;3],[1.0;3])-21.0).abs()<0.0001);assert!((luminance([0.5;3])-0.214041).abs()<0.00001);}
    #[test]fn text_remains_readable_across_colors(){for r in 0..=8{for g in 0..=8{for b in 0..=8{let p=select([r as f32/8.0,g as f32/8.0,b as f32/8.0]);assert!(contrast(p.background,p.primary)>=4.5);assert!(contrast(p.background,p.secondary)>=4.4999);}}}}
    #[test]fn light_and_dark_backgrounds(){assert_eq!(select([1.0;3]).primary,[0.0;3]);assert_eq!(select([0.0;3]).primary,[1.0;3]);}
}
