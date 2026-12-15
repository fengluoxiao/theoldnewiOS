#[path="../../../runtime/src/frameworks/uikit/oldnewios_pixel_geometry/rect.rs"]
mod geometry;

#[test]
fn expands_edges_on_the_requested_pixel_grid() {
    for (rect,scale,want) in [
        ([1.25,2.25,4.5,5.5],1.0,[1.0,2.0,5.0,6.0]),
        ([1.25,2.25,4.5,5.5],2.0,[1.0,2.0,5.0,6.0]),
        ([-1.25,-2.25,4.5,5.5],2.0,[-1.5,-2.5,5.0,6.0]),
        ([0.0,0.0,12.0,8.0],3.0,[0.0,0.0,12.0,8.0]),
        ([2.0,3.0,-1.0,-2.0],1.0,[2.0,3.0,-1.0,-2.0]),
    ] {assert_eq!(geometry::integral(rect,scale),want);}
}
#[test]
fn upper_edge_tolerance_does_not_add_a_whole_pixel() {
    let half=f32::EPSILON*0.5;
    assert_eq!(geometry::integral([0.0,0.0,half,half],1.0),[0.0;4]);
    assert_eq!(geometry::integral([0.0,0.0,f32::EPSILON,f32::EPSILON],1.0),[0.0,0.0,1.0,1.0]);
}
#[test]
fn null_rect_is_returned_verbatim_and_invalid_scales_keep_ieee_results() {
    let null=[f32::INFINITY,f32::INFINITY,0.0,0.0];
    for scale in [0.0,1.0,2.0,f32::NAN] {assert_eq!(geometry::integral(null,scale),null);}
    assert!(geometry::integral([1.0,2.0,3.0,4.0],0.0).iter().all(|v|v.is_nan()));
    let negative_zero=geometry::integral([-0.0,-0.0,0.0,0.0],2.0);
    assert_eq!(negative_zero[0].to_bits(),(-0.0f32).to_bits());
}
