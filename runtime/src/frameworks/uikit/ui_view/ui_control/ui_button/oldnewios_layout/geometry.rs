/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Apply edge insets to the available content area before fitting the content.
fn inset([x,y,w,h]:[f32;4],[top,left,bottom,right]:[f32;4])->[f32;4] {
    [x+left,y+top,(w-left-right).max(0.0),(h-top-bottom).max(0.0)]
}
fn place([x,y,w,h]:[f32;4],image:[f32;2],title:[f32;2],horizontal:i32,vertical:i32)
    ->([f32;4],[f32;4])
{
    let iw=image[0].min(w).max(0.0);
    let tw=if horizontal==3{w-iw}else{title[0].min(w-iw).max(0.0)};
    let start=x+match horizontal{1|3=>0.0,2=>w-iw-tw,_=>(w-iw-tw)*0.5};
    let fit=|start,width,height:f32|{
        let height=if vertical==3{h}else{height.min(h).max(0.0)};
        let top=y+match vertical{1|3=>0.0,2=>h-height,_=>(h-height)*0.5};
        [start,top,width,height]
    };
    (fit(start,iw,image[1]),fit(start+iw,tw,title[1]))
}
pub(super) fn rectangles(content:[f32;4],image:[f32;2],title:[f32;2],
    horizontal:i32,vertical:i32,image_insets:[f32;4],title_insets:[f32;4])
    ->([f32;4],[f32;4])
{
    let image_rect=place(inset(content,image_insets),image,title,horizontal,vertical).0;
    // Keep the title's layout independent from imageEdgeInsets.
    let title_rect=place(inset(content,title_insets),image,title,horizontal,vertical).1;
    (image_rect,title_rect)
}
