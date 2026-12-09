/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Read the renderbuffer selected for presentation, preserving guest GL state.
use super::*;

/// ES1 presentation storage belongs to its native EAGL context. Retain one
/// texture and redefine storage only when the drawable size changes.
#[derive(Default)]
pub(super) struct Es1PresentTexture {
    name: GLuint,
    size: (GLsizei, GLsizei),
}
impl Es1PresentTexture {
    pub(super) fn name(&self) -> GLuint { self.name }
    pub(super) unsafe fn destroy(&mut self, gles: &mut dyn GLES) {
        if self.name != 0 { gles.DeleteTextures(1, &self.name); }
        self.name = 0;
        self.size = (0, 0);
    }
    pub(super) unsafe fn bind(&mut self, gles: &mut dyn GLES, width: GLsizei, height: GLsizei) -> GLuint {
        let fresh = self.name == 0;
        if fresh {
            gles.GenTextures(1, &mut self.name);
        }
        gles.BindTexture(gles11::TEXTURE_2D, self.name);
        if fresh || self.size != (width, height) {
            gles.TexImage2D(gles11::TEXTURE_2D, 0, gles11::RGB as GLint,
                width, height, 0, gles11::RGB, gles11::UNSIGNED_BYTE, std::ptr::null());
            self.size = (width, height);
        }
        self.name
    }
}

/// SDL's UIKit swap binds its own drawable renderbuffer. Preserve the guest's
/// selection across that native boundary, including independent READ/DRAW FBOs.
pub(super) struct PresentBindings {
    renderbuffer: GLuint,
    draw: GLuint,
    read: Option<GLuint>,
}
impl PresentBindings {
    pub(super) unsafe fn capture(gles: &mut dyn GLES) -> Self {
        Self {
            renderbuffer: get_int(gles, gles11::RENDERBUFFER_BINDING_OES) as GLuint,
            draw: get_int(gles, gles11::FRAMEBUFFER_BINDING_OES) as GLuint,
            read: has_split_bindings(gles).then(|| get_int(gles, 0x8caa) as GLuint),
        }
    }
    pub(super) unsafe fn restore(&self, gles: &mut dyn GLES) {
        gles.BindRenderbufferOES(gles11::RENDERBUFFER_OES, self.renderbuffer);
        gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES, self.draw);
        if let Some(read) = self.read {
            gles.BindFramebufferOES(0x8ca8, read);
        }
    }
}

pub(super) unsafe fn has_split_bindings(gles: &mut dyn GLES) -> bool {
    let version = gles.GetString(gles11::VERSION);
    if !version.is_null()
        && std::ffi::CStr::from_ptr(version.cast())
            .to_bytes()
            .starts_with(b"OpenGL ES 3")
    {
        return true;
    }
    let extensions = gles.GetString(gles11::EXTENSIONS);
    !extensions.is_null()
        && std::ffi::CStr::from_ptr(extensions.cast())
            .to_bytes()
            .split(|byte| *byte == b' ')
            .any(|extension| extension == b"GL_APPLE_framebuffer_multisample")
}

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
    // APPLE multisample and ES3 maintain separate read/draw bindings.
    // GL_FRAMEBUFFER aliases DRAW for queries but changes BOTH on binding.
    // Only touch READ: a game's multisample source must survive presentation.
    let split = has_split_bindings(gles);
    let (target, binding) = if split {
        (0x8ca8, 0x8caa)
    } else {
        (gles11::FRAMEBUFFER_OES, gles11::FRAMEBUFFER_BINDING_OES)
    };
    let previous = get_int(gles, binding) as GLuint;
    let mut attachment_type = 0;
    let mut attachment_name = 0;
    if previous != 0 {
        gles.GetFramebufferAttachmentParameterivOES(
            target,
            gles11::COLOR_ATTACHMENT0_OES,
            0x8cd0,
            &mut attachment_type,
        );
        gles.GetFramebufferAttachmentParameterivOES(
            target,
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
        gles.BindFramebufferOES(target, temporary);
        gles.FramebufferRenderbufferOES(
            target,
            gles11::COLOR_ATTACHMENT0_OES,
            gles11::RENDERBUFFER_OES,
            renderbuffer,
        );
    }
    let complete = gles.CheckFramebufferStatusOES(target) == 0x8cd5;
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
    gles.BindFramebufferOES(target, previous);
    complete.then_some((pixels, width as u32, height as u32))
}
