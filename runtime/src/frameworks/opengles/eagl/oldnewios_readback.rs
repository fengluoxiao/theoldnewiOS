/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Read the renderbuffer selected for presentation, preserving guest GL state.
use super::*;

pub(super) unsafe fn read(gles: &mut dyn GLES, mut pixels: Vec<u8>) -> Option<(Vec<u8>, u32, u32)> {
    let renderbuffer = get_int(gles, gles11::RENDERBUFFER_BINDING_OES) as GLuint;
    let (width, height) = get_renderbuffer_size(gles);
    if width <= 0 || height <= 0 {
        return None;
    }
    let size = (width as usize)
        .checked_mul(height as usize)?
        .checked_mul(4)?;
    // A failed native ReadPixels must never expose uninitialized Rust memory.
    pixels.clear();
    pixels.resize(size, 0);
    let previous = get_int(gles, gles11::FRAMEBUFFER_BINDING_OES) as GLuint;
    let mut attachment_type = 0;
    let mut attachment_name = 0;
    if previous != 0 {
        gles.GetFramebufferAttachmentParameterivOES(
            gles11::FRAMEBUFFER_OES,
            gles11::COLOR_ATTACHMENT0_OES,
            0x8cd0,
            &mut attachment_type,
        );
        gles.GetFramebufferAttachmentParameterivOES(
            gles11::FRAMEBUFFER_OES,
            gles11::COLOR_ATTACHMENT0_OES,
            0x8cd1,
            &mut attachment_name,
        );
    }
    // Merely having a nonzero FBO does not make it the presentation source:
    // an app may leave a texture or another renderbuffer attached/bound.
    let reuse = previous != 0
        && attachment_type as u32 == gles11::RENDERBUFFER_OES
        && attachment_name as u32 == renderbuffer;
    let mut temporary = 0;
    if !reuse {
        gles.GenFramebuffersOES(1, &mut temporary);
        gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES, temporary);
        gles.FramebufferRenderbufferOES(
            gles11::FRAMEBUFFER_OES,
            gles11::COLOR_ATTACHMENT0_OES,
            gles11::RENDERBUFFER_OES,
            renderbuffer,
        );
    }
    let complete = gles.CheckFramebufferStatusOES(gles11::FRAMEBUFFER_OES) == 0x8cd5;
    if complete {
        // RGBA rows must be tightly packed even when the guest selected an
        // alignment of 8. Otherwise odd-width rows can overrun width*height*4.
        let alignment = get_int(gles, gles11::PACK_ALIGNMENT);
        gles.PixelStorei(gles11::PACK_ALIGNMENT, 1);
        gles.Finish();
        gles.ReadPixels(
            0,
            0,
            width,
            height,
            gles11::RGBA,
            gles11::UNSIGNED_BYTE,
            pixels.as_mut_ptr().cast(),
        );
        gles.PixelStorei(gles11::PACK_ALIGNMENT, alignment);
    } else {
        log!(
            "Cannot present renderbuffer {}: incomplete read framebuffer",
            renderbuffer
        );
    }
    if temporary != 0 {
        gles.DeleteFramebuffersOES(1, &temporary);
    }
    gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES, previous);
    complete.then_some((pixels, width as u32, height as u32))
}
