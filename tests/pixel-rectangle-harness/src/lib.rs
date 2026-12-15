#[path="../../../runtime/src/frameworks/uikit/oldnewios_pixel_geometry/rect.rs"]
mod geometry;
#[path="../../../runtime/src/frameworks/core_animation/ca_layer/oldnewios_raster_size.rs"]
mod raster;
#[path="../../../engine/src/matrix.rs"]
pub mod matrix;
#[path="../../../runtime/src/frameworks/core_animation/ca_layer/oldnewios_replicator/instances.rs"]
mod replication;
#[path="../../../runtime/src/frameworks/uikit/ui_view/ui_control/ui_button/oldnewios_layout/geometry.rs"]
mod button;
#[path="../../../runtime/src/frameworks/media_player/native_media/artwork_color/palette.rs"]
mod artwork_palette;

#[test]
fn button_symmetric_image_edges_limit_content_without_erasing_the_icon() {
    let (image,_)=button::rectangles([0.0,0.0,69.0,27.0],[29.0,27.0],[0.0;2],
        0,0,[0.0,20.0,0.0,20.0],[0.0;4]);
    assert_eq!(image,[20.0,0.0,29.0,27.0]);
    let (image,_)=button::rectangles([0.0,0.0,80.0,40.0],[20.0,20.0],[0.0;2],
        0,0,[10.0,30.0,10.0,30.0],[0.0;4]);
    assert_eq!(image,[30.0,10.0,20.0,20.0]);
}
#[test]
fn button_signed_image_edges_shift_only_the_image() {
    let base=button::rectangles([0.0,0.0,100.0,40.0],[20.0,20.0],[40.0,16.0],
        0,0,[0.0;4],[0.0;4]);
    let moved=button::rectangles([0.0,0.0,100.0,40.0],[20.0,20.0],[40.0,16.0],
        0,0,[0.0,10.0,0.0,-10.0],[0.0;4]);
    assert_eq!(base.0,[20.0,10.0,20.0,20.0]);
    assert_eq!(moved.0,[30.0,10.0,20.0,20.0]);
    assert_eq!(base.1,moved.1);
}
#[test]
fn replica_placements_include_the_first_instance_and_accumulate_local_transforms() {
    use matrix::Matrix;
    let mut step=Matrix::<4>::identity().columns().to_owned();
    step[3][0]=30.0;step[3][1]=7.0;
    let locations=replication::placements(3,Matrix::translate_3d(100.0,200.0,0.0),
        Matrix::from_columns(step)).map(|p|p.transform([2.0,3.0,0.0,1.0])).collect::<Vec<_>>();
    assert_eq!(locations,[[102.0,203.0,0.0,1.0],[132.0,210.0,0.0,1.0],[162.0,217.0,0.0,1.0]]);
    assert_eq!(replication::placements(0,Matrix::identity(),Matrix::identity()).count(),0);
    assert_eq!(replication::placements(-1,Matrix::identity(),Matrix::identity()).count(),0);
}

#[test]
fn backing_preserves_rounding_and_handles_empty_bounds() {
    assert_eq!(raster::dimensions([2.0,-3.0],[31.6,17.4]),Ok(Some((32,17,128))));
    assert_eq!(raster::dimensions([0.0;2],[0.0,10.0]),Ok(None));
    assert_eq!(raster::dimensions([0.0;2],[0.49,10.0]),Ok(None));
    assert_eq!(raster::dimensions([0.0;2],[0.5,10.0]),Ok(Some((1,10,4))));
}
#[test]
fn backing_rejects_non_finite_and_negative_geometry() {
    for value in [f32::INFINITY,f32::NEG_INFINITY,f32::NAN] {
        assert!(raster::dimensions([value,0.0],[32.0;2]).is_err());
        assert!(raster::dimensions([0.0;2],[32.0,value]).is_err());
    }
    assert!(raster::dimensions([0.0;2],[-1.0,32.0]).is_err());
}
#[test]
fn backing_rejects_stride_and_total_arm32_overflow() {
    assert_eq!(raster::dimensions([0.0;2],[u32::MAX as f32,1.0]),Err("extent exceeds ARM32 size"));
    assert_eq!(raster::dimensions([0.0;2],[1_073_741_824.0,1.0]),Err("row byte count overflow"));
    assert_eq!(raster::dimensions([0.0;2],[32_768.0,32_768.0]),Err("bitmap byte count overflow"));
    assert_eq!(raster::dimensions([0.0;2],[4096.0,4096.0]),Ok(Some((4096,4096,16384))));
}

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
