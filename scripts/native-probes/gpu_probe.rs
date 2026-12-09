//! CI-only native ES2 draw-state observation. Never skip or rewrite a draw.
//! Snapshots are deliberately bounded and are not performance measurements.
use super::{gles2_raw as gl, GLES};
use crate::mem::{ConstVoidPtr, Mem};
use std::{
    collections::{HashMap, HashSet, VecDeque},
    sync::{LazyLock, Mutex},
    time::Instant,
};
static ENABLED: LazyLock<bool> =
    LazyLock::new(|| std::env::var_os("OLDNEWIOS_GPU_STATE_TRACE").is_some());
#[derive(Default)]
struct State {
    frames: HashMap<u32, (u32, u32)>,
    programs: HashSet<(u32, u32)>,
    buffers: HashMap<(u32, u32), Vec<u8>>,
    buffer_valid: HashMap<(u32,u32),Vec<bool>>,
    buffer_order: VecDeque<(u32,u32)>,
    start: Option<Instant>,
    snapshots: u32,
    caller_traces: u32,
}
static STATE: LazyLock<Mutex<State>> = LazyLock::new(|| Mutex::new(State::default()));
pub fn want_call_stack() -> bool {
    if !*ENABLED {return false;}
    let mut state=STATE.lock().unwrap();
    if state.caller_traces>=12 || !state.start.is_some_and(|start|start.elapsed().as_secs()>=135) {
        return false;
    }
    state.caller_traces+=1;true
}
pub fn frame(context: u32) {
    if !*ENABLED {
        return;
    }
    let mut state = STATE.lock().unwrap();
    let frame = state.frames.entry(context).or_default();
    frame.0 += 1;
    frame.1 = 0;
}
// Observe the actual guest draw framebuffer before any presenter/compositor
// copy. Read only complete single-sample ES2 targets; preserve packing and do
// not consume the guest's GL error state or alter any framebuffer binding.
pub unsafe fn after_draw(gles: &mut dyn GLES, context: u32) {
    if !*ENABLED || !gles.is_es2() {return;}
    let (frame,draw)={
        let state=STATE.lock().unwrap();
        let Some(&(frame,draw))=state.frames.get(&context) else {return;};
        if !(frame<2 || frame%120==0) || draw==0 || draw>48 || state.snapshots>2400 {return;}
        (frame,draw)
    };
    let fbo=integer(0x8ca6);
    // APPLE_framebuffer_multisample, already checked by the native API suite.
    if integer(0x8caa)!=fbo || integer(0x80a8)!=0 || gl::CheckFramebufferStatus(0x8d40)!=0x8cd5 {return;}
    let mut viewport=[0;4];gl::GetIntegerv(0x0ba2,viewport.as_mut_ptr());
    if viewport[2]<=0 || viewport[3]<=0 {return;}
    let pack=integer(0x0d05);gl::PixelStorei(0x0d05,1);
    let mut samples=[[0u8;4];5];
    for (pixel,(fx,fy)) in samples.iter_mut().zip([(0.5,0.5),(0.1,0.1),(0.9,0.1),(0.1,0.9),(0.9,0.9)]) {
        let x=viewport[0]+(viewport[2] as f64*fx) as i32;
        let y=viewport[1]+(viewport[3] as f64*fy) as i32;
        gl::ReadPixels(x,y,1,1,0x1908,0x1401,pixel.as_mut_ptr().cast());
    }
    gl::PixelStorei(0x0d05,pack);
    eprintln!("[CI-GPU-PIXELS] ctx={context:x} frame={frame} draw={draw} fbo={fbo} program={} center/TL/TR/BL/BR={samples:?}",integer(0x8b8d));
}
// A multisample draw cannot be read directly. Observe its existing resolve
// destination after the application's resolve, then restore the READ binding.
pub unsafe fn after_resolve(gles: &mut dyn GLES, context: u32) {
    if !*ENABLED || !gles.is_es2() { return; }
    let read=integer(0x8caa);
    let draw=integer(0x8ca6);
    if draw==0 || read==draw { return; }
    gl::BindFramebuffer(0x8ca8,draw as u32);
    after_draw(gles,context);
    gl::BindFramebuffer(0x8ca8,read as u32);
}
unsafe fn integer(name: u32) -> i32 {
    let mut value = 0;
    gl::GetIntegerv(name, &mut value);
    value
}
pub unsafe fn upload(
    gles: &mut dyn GLES,
    context: u32,
    target: u32,
    offset: i32,
    size: i32,
    data: ConstVoidPtr,
    mem: &Mem,
    replace: bool,
) {
    if !*ENABLED || !gles.is_es2() || !matches!(target, 0x8892 | 0x8893) || size < 0 || offset < 0 {
        return;
    }
    let buffer = integer(if target == 0x8892 { 0x8894 } else { 0x8895 }) as u32;
    if buffer == 0 {
        return;
    }
    let mut state = STATE.lock().unwrap();
    let key=(context,buffer);
    if let Some(index)=state.buffer_order.iter().position(|&entry|entry==key) {
        state.buffer_order.remove(index);
    } else if state.buffers.len()>=256 {
        if let Some(old)=state.buffer_order.pop_front() {
            state.buffers.remove(&old);state.buffer_valid.remove(&old);
        }
    }
    state.buffer_order.push_back(key);
    let bytes = state.buffers.entry(key).or_default();
    if replace {
        bytes.clear();
        bytes.resize((size as usize).min(4096), 0);
    }
    let tracked_length=bytes.len();
    let offset = offset as usize;
    let input=if !data.is_null() && offset<tracked_length {
        let length=(size as usize).min(tracked_length-offset);
        mem.get_bytes_fallible(data.cast(),length as u32)
    } else {None};
    if let Some(input)=input {
        bytes[offset..offset+input.len()].copy_from_slice(input);
    }
    let valid=state.buffer_valid.entry(key).or_default();
    if replace {valid.clear();valid.resize(tracked_length,false);}
    if let Some(input)=input {
        valid[offset..offset+input.len()].fill(true);
    }
}
pub unsafe fn draw(
    gles: &mut dyn GLES,
    mem: &Mem,
    context: u32,
    mode: u32,
    count: i32,
    index_type: u32,
) {
    if !*ENABLED || !gles.is_es2() {
        return;
    }
    let (frame, draw, first, seconds) = {
        let mut state = STATE.lock().unwrap();
        let now = Instant::now();
        let start = *state.start.get_or_insert(now);
        let frame = state.frames.entry(context).or_default();
        if !(frame.0 < 2 || frame.0 % 120 == 0) || frame.1 >= 48 {
            return;
        }
        frame.1 += 1;
        let (frame, draw) = (frame.0, frame.1);
        if state.snapshots >= 2400 {
            return;
        }
        state.snapshots += 1;
        let program = integer(0x8b8d) as u32;
        (
            frame,
            draw,
            state.programs.insert((context, program)),
            now.duration_since(start).as_secs_f64(),
        )
    };
    let program = integer(0x8b8d) as u32;
    let mut viewport = [0; 4];
    let mut scissor = [0; 4];
    let mut mask = [0u8; 4];
    gl::GetIntegerv(0x0ba2, viewport.as_mut_ptr());
    gl::GetIntegerv(0x0c10, scissor.as_mut_ptr());
    gl::GetBooleanv(0x0c23, mask.as_mut_ptr());
    eprintln!("[CI-GPU] t={seconds:.2} ctx={context:x} frame={frame} draw={draw} mode={mode:x} count={count} index={index_type:x} program={program} fbo={} viewport={viewport:?} scissor_on={} scissor={scissor:?} color_mask={mask:?} blend_on={} blend_rgb={:x}/{:x} blend_alpha={:x}/{:x} blend_eq={:x}/{:x} depth_on={} depth_func={:x} cull_on={} cull_face={:x}",
        integer(0x8ca6),gl::IsEnabled(0x0c11),gl::IsEnabled(0x0be2),integer(0x80c9),integer(0x80c8),integer(0x80cb),integer(0x80ca),integer(0x8009),integer(0x883d),gl::IsEnabled(0x0b71),integer(0x0b74),gl::IsEnabled(0x0b44),integer(0x0b45));
    let framebuffer=integer(0x8ca6) as u32;
    let status=gl::CheckFramebufferStatus(0x8d40);
    eprintln!("[CI-GPU-FRAMEBUFFER] ctx={context:x} frame={frame} draw={draw} fbo={framebuffer} status={status:x}");
    if framebuffer!=0 {
        for attachment in [0x8ce0u32,0x8d00,0x8d20] {
            let mut kind=0;let mut name=0;
            gl::GetFramebufferAttachmentParameteriv(0x8d40,attachment,0x8cd0,&mut kind);
            gl::GetFramebufferAttachmentParameteriv(0x8d40,attachment,0x8cd1,&mut name);
            eprintln!("[CI-GPU-ATTACHMENT] fbo={framebuffer} slot={attachment:x} kind={kind:x} name={name}");
        }
    }
    if program == 0 {
        return;
    }
    let mut attributes = 0;
    gl::GetProgramiv(program, 0x8b89, &mut attributes);
    for index in 0..attributes.clamp(0, 16) as u32 {
        let mut name = [0u8; 256];
        let (mut length, mut size, mut kind) = (0, 0, 0);
        gl::GetActiveAttrib(
            program,
            index,
            255,
            &mut length,
            &mut size,
            &mut kind,
            name.as_mut_ptr().cast(),
        );
        let location = gl::GetAttribLocation(program, name.as_ptr().cast());
        if location < 0 {
            continue;
        }
        let mut values = [0; 5];
        for (slot, property) in [0x8622, 0x8623, 0x8625, 0x886a, 0x889f]
            .into_iter()
            .enumerate()
        {
            gl::GetVertexAttribiv(location as u32, property, &mut values[slot]);
        }
        let mut pointer = std::ptr::null_mut();
        gl::GetVertexAttribPointerv(location as u32, 0x8645, &mut pointer);
        let mut stride = 0;
        gl::GetVertexAttribiv(location as u32, 0x8624, &mut stride);
        let bytes = if values[4] != 0 {
            let state = STATE.lock().unwrap();
            let offset = pointer as usize;
            let known=state.buffer_valid.get(&(context,values[4] as u32))
                .and_then(|mask|mask.get(offset..(offset+64).min(mask.len())))
                .is_some_and(|mask|!mask.is_empty() && mask.iter().all(|known|*known));
            if known {state
                .buffers
                .get(&(context, values[4] as u32))
                .and_then(|b| b.get(offset..(offset + 64).min(b.len())))
                .unwrap_or(&[])
                .to_vec()} else {Vec::new()}
        } else if mem.is_host_ptr_in_guest_mem(pointer) {
            let guest = mem.host_ptr_to_guest_ptr(pointer).cast::<u8>();
            mem.get_bytes_fallible(guest.cast(), 64).unwrap_or(&[]).to_vec()
        } else {
            Vec::new()
        };
        let text = String::from_utf8_lossy(&name[..(length as usize).min(255)]);
        eprintln!("[CI-GPU-ATTR] ctx={context:x} frame={frame} draw={draw} program={program} name={text:?} location={location} shader_type={kind:x} enabled/size/type/normalized/vbo={values:x?} stride={stride} pointer={pointer:?} first_bytes={bytes:02x?}");
    }
    let mut uniforms = 0;
    gl::GetProgramiv(program, 0x8b86, &mut uniforms);
    let active_texture = integer(0x84e0);
    for index in 0..uniforms.clamp(0, 48) as u32 {
        let mut name = [0u8; 256];
        let (mut length, mut size, mut kind) = (0, 0, 0);
        gl::GetActiveUniform(
            program,
            index,
            255,
            &mut length,
            &mut size,
            &mut kind,
            name.as_mut_ptr().cast(),
        );
        let location = gl::GetUniformLocation(program, name.as_ptr().cast());
        if location < 0 {
            continue;
        }
        let text = String::from_utf8_lossy(&name[..(length as usize).min(255)]);
        if kind == 0x8b5e {
            let mut unit = 0;
            gl::GetUniformiv(program, location, &mut unit);
            if unit >= 0 && unit < integer(0x8b4d) {
                gl::ActiveTexture(0x84c0 + unit as u32);
                let texture = integer(0x8069);
                let mut settings = [0; 4];
                for (i, p) in [0x2801, 0x2800, 0x2802, 0x2803].into_iter().enumerate() {
                    gl::GetTexParameteriv(0x0de1, p, &mut settings[i]);
                }
                eprintln!("[CI-GPU-SAMPLER] ctx={context:x} frame={frame} draw={draw} program={program} name={text:?} unit={unit} tex2d={texture} min/mag/wrap_s/wrap_t={settings:x?}");
            }
        } else if kind == 0x1406 || matches!(kind,0x8b50..=0x8b52|0x8b5a..=0x8b5c) {
            let mut values = [0.0f32; 16];
            gl::GetUniformfv(program, location, values.as_mut_ptr());
            eprintln!("[CI-GPU-UNIFORM] ctx={context:x} frame={frame} draw={draw} program={program} name={text:?} kind={kind:x} size={size} values={values:?}");
        }
    }
    gl::ActiveTexture(active_texture as u32);
    if first {
        let mut shaders = [0u32; 8];
        let mut count = 0;
        gl::GetAttachedShaders(program, 8, &mut count, shaders.as_mut_ptr());
        for shader in shaders.into_iter().take(count.clamp(0, 8) as usize) {
            let mut source = vec![0u8; 8193];
            let mut length = 0;
            gl::GetShaderSource(shader, 8192, &mut length, source.as_mut_ptr().cast());
            eprintln!(
                "[CI-GPU-SHADER] ctx={context:x} program={program} shader={shader} source={:?}",
                String::from_utf8_lossy(&source[..(length as usize).min(8192)])
            );
        }
    }
}
