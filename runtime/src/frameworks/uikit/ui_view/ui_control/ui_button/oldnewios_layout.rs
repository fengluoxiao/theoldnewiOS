/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
mod geometry;
fn sizes(env: &mut Environment, this: id) -> (CGSize, CGSize) {
    let image: id = msg![env;this currentImage];
    // An indirect struct result from messaging nil is not initialized by
    // objc_msgSend_stret on ARM32. Absent content has a known zero size here.
    let image: CGSize = if image == nil {
        CGSize::default()
    } else {
        msg![env;image size]
    };
    let title: id = msg![env;this currentTitle];
    let label: id = msg![env;this titleLabel];
    let font: id = msg![env;label font];
    let title: CGSize = if title == nil {
        CGSize::default()
    } else {
        msg![env;title sizeWithFont:font]
    };
    (image, title)
}
pub(super) fn fitting(env: &mut Environment, this: id) -> CGSize {
    let (image, title) = sizes(env, this);
    let background: id = msg![env;this currentBackgroundImage];
    let background: CGSize = if background == nil {
        CGSize::default()
    } else {
        msg![env;background size]
    };
    let inset = env
        .objc
        .borrow::<UIButtonHostObject>(this)
        .content_edge_insets;
    CGSize {
        width: ((image.width + title.width).max(background.width) + inset.left + inset.right)
            .max(0.0)
            .ceil(),
        height: (image.height.max(title.height).max(background.height) + inset.top + inset.bottom)
            .max(0.0)
            .ceil(),
    }
}
pub(super) fn inset(rect: CGRect, insets: UIEdgeInsets) -> CGRect {
    CGRect {
        origin: CGPoint {
            x: rect.origin.x + insets.left,
            y: rect.origin.y + insets.top,
        },
        size: CGSize {
            width: (rect.size.width - insets.left - insets.right).max(0.0),
            height: (rect.size.height - insets.top - insets.bottom).max(0.0),
        },
    }
}
fn vertical(mut rect: CGRect, content: CGRect, alignment: NSInteger) -> CGRect {
    rect.size.height = rect.size.height.min(content.size.height).max(0.0);
    rect.origin.y = content.origin.y
        + match alignment {
            UIControlContentVerticalAlignmentTop => 0.0,
            UIControlContentVerticalAlignmentBottom => content.size.height - rect.size.height,
            UIControlContentVerticalAlignmentFill => {
                rect.size.height = content.size.height;
                0.0
            }
            _ => (content.size.height - rect.size.height) / 2.0,
        };
    rect
}
pub(super) fn rectangles(env: &mut Environment, this: id, content: CGRect) -> (CGRect, CGRect) {
    let (image, title) = sizes(env, this);
    let host = env.objc.borrow::<UIButtonHostObject>(this);
    let (horizontal, vertical_align, image_insets, title_insets) = (
        host.content_horizontal_alignment,
        host.content_vertical_alignment,
        host.image_edge_insets,
        host.title_edge_insets,
    );
    let edges=|value:UIEdgeInsets|[value.top,value.left,value.bottom,value.right];
    let (image,title)=geometry::rectangles(
        [content.origin.x,content.origin.y,content.size.width,content.size.height],
        [image.width,image.height],[title.width,title.height],horizontal,vertical_align,
        edges(image_insets),edges(title_insets));
    let rect=|[x,y,width,height]:[f32;4]|CGRect{origin:CGPoint{x,y},size:CGSize{width,height}};
    (rect(image),rect(title))
}
