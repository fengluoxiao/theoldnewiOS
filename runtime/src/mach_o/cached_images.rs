/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Optional original ARM32 framework images. Sources remain in an imported
//! pack; no old OS is booted and no code is compiled for the host CPU.
use super::{
    shared_cache::{ExportValue, Index, Layout},
    DyldIndirectSymbolInfo, MachO, Section, SectionType,
};
use crate::{
    dyld,
    mem::{Mem, Ptr},
};
use std::{
    collections::{HashMap, HashSet, VecDeque},
    fs::File,
    io,
    path::Path,
};
mod manifest;
use manifest::paths as manifest_paths;

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}
pub(crate) fn restore_import_stub(mem: &mut Mem, address: u32, size: u32) -> io::Result<()> {
    if !matches!(size, 12 | 16) {
        return Err(invalid("unsupported original ARM32 import-stub encoding"));
    }
    let pointer = mem.alloc(4).cast::<u32>();
    mem.write(pointer, 0u32);
    let code = Ptr::<u32, true>::from_bits(address);
    if size == 12 {
        mem.write(code, 0xe59fc000u32);
        mem.write(code + 1, 0xe59cf000u32);
        mem.write(code + 2, pointer.to_bits());
    } else {
        mem.write(code, 0xe59fc004u32);
        mem.write(code + 1, 0xe08fc00cu32);
        mem.write(code + 2, 0xe59cf000u32);
        mem.write(code + 3, pointer.to_bits().wrapping_sub(address + 12));
    }
    Ok(())
}
fn host_symbol(name: &str) -> bool {
    if name.starts_with("_OBJC_CLASS_$_") || name.starts_with("_OBJC_METACLASS_$_") {
        return true;
    }
    dyld::search_host_dylibs(|library| library.function_exports, name).is_some()
        || dyld::search_host_dylibs(|library| library.constant_exports, name).is_some()
}
fn blank(name: String) -> MachO {
    MachO {
        name,
        dynamic_libraries: vec![],
        sections: vec![],
        exported_symbols: HashMap::new(),
        dynamic_exports: HashMap::new(),
        external_relocations: vec![],
        entry_point_pc: None,
        entry_point_is_lc_main: false,
        last_segment_end: 0,
        text_base: 0,
    }
}
fn section(section: &super::shared_cache::Section, slide: u32) -> Section {
    Section {
        name: section.name.clone(),
        addr: section.address + slide,
        size: section.size,
        // Cached pointers are already bound. Imports are reconstructed below;
        // there is no standalone indirect-symbol table to feed the lazy linker.
        type_: if section.flags & 0xff == 9 {
            SectionType::ModInitFuncPointers
        } else {
            SectionType::Normal
        },
        dyld_indirect_symbol_info: None,
    }
}

/// The pack declares which original frameworks should supersede translation
/// providers. Unlisted dependencies keep their modern/HLE implementations.
/// This is framework-level policy, never an application/version/PC exception.
#[derive(Default)]
pub(crate) struct ImageSet {
    pub images: Vec<MachO>,
    pub constant_strings: Vec<MachO>,
}
pub(crate) fn load(imports: &[String], mem: &mut Mem) -> Result<ImageSet, String> {
    let mut candidates = Vec::new();
    let mut required = HashSet::new();
    // This core uses original UIKit. A previous resource pack must produce a
    // clear missing-provider error, not silently revive the HLE view classes.
    const UIKIT: &str = "/System/Library/Frameworks/UIKit.framework/UIKit";
    if imports.iter().any(|path| path == UIKIT) { required.insert(UIKIT.to_owned()); }
    for key in ["OLDNEWIOS_RESOURCE_ROOT", "OLDNEWIOS_SYSTEM_RESOURCE_ROOT"] {
        let Some(root) = std::env::var_os(key) else {
            continue;
        };
        let root = Path::new(&root).to_owned();
        let manifest = root.join("System/Library/dyld/OldNewiOSFrameworks.plist");
        if !manifest.is_file() {
            continue;
        }
        let metadata = plist::Value::from_reader(File::open(&manifest)
            .map_err(|error| format!("Original framework manifest: {error}"))?)
            .map_err(|error| format!("Original framework manifest: {error}"))?;
        let images = manifest_paths(&metadata, "Images", true)
            .map_err(|error| format!("Original framework manifest: {error}"))?;
        let mandatory = manifest_paths(&metadata, "RequiredOriginalImages", false)
            .map_err(|error| format!("Original framework manifest: {error}"))?;
        if !mandatory.is_subset(&images) {
            return Err("Original framework manifest requires an image it does not provide".into());
        }
        required.extend(mandatory);
        candidates.push((key, root, manifest, images));
    }
    // A per-app legacy pack must not silently override a shared system pack
    // that requires the original framework. Select one complete cache image
    // set; never combine rebased addresses from different cache versions.
    let choice = manifest::choose(candidates.iter().map(|candidate| &candidate.3), &required);
    if let Some(choice) = choice {
        let (key, root, manifest, _) = candidates.into_iter().nth(choice).unwrap();
        log!("[CACHED-FRAMEWORK] selected manifest from {}", key);
        return load_pack(&root, &manifest, imports, mem).map_err(|error| {
            log!("[CACHED-FRAMEWORK-FAILURE] {}", error);
            format!("Original framework pack: {error}")
        });
    }
    if !required.is_empty() {
        return Err("Original UIKit is required. Import a complete iOS 9 UIKit system resource pack; the installed resource sets do not provide every required original image".into());
    }
    Ok(ImageSet::default())
}
fn load_pack(
    root: &Path,
    manifest: &Path,
    imports: &[String],
    mem: &mut Mem,
) -> io::Result<ImageSet> {
    let metadata = plist::Value::from_reader(File::open(manifest)?)
        .map_err(|_| invalid("invalid framework manifest"))?;
    let allowed = manifest_paths(&metadata, "Images", true)?;
    if !imports.iter().any(|import| allowed.contains(import)) {
        return Ok(ImageSet::default());
    }
    let mut source = File::open(root.join("System/Library/dyld/dyld_shared_cache_armv7"))?;
    let index = Index::read(&mut source)?;
    log!(
        "[CACHED-FRAMEWORK] indexed {} cache install names",
        index.images.len()
    );
    let mut pending: VecDeque<String> = imports
        .iter()
        .filter(|path| allowed.contains(*path))
        .cloned()
        .collect();
    let mut selected = HashMap::<u32, Layout>::new();
    while let Some(path) = pending.pop_front() {
        let address = index
            .image(&path)
            .ok_or_else(|| invalid("selected framework is absent from cache"))?
            .address;
        if selected.contains_key(&address) {
            continue;
        }
        let layout = index.layout(&mut source, &path)?;
        pending.extend(
            layout
                .dependencies
                .iter()
                .filter(|path| allowed.contains(*path))
                .cloned(),
        );
        selected.insert(address, layout);
    }
    // Version-one ARM32 caches use one contiguous virtual/file span. Check
    // that property explicitly; never reinterpret a different format as this.
    let original_base = index.mappings[0].address;
    let mut span = 0u32;
    for mapping in &index.mappings {
        if mapping.address.checked_sub(original_base) != Some(span)
            || mapping.file_offset != span as u64
        {
            return Err(invalid(
                "noncontiguous ARM32 cache layout is not implemented",
            ));
        }
        span = span
            .checked_add(mapping.size)
            .ok_or_else(|| invalid("cache span overflow"))?;
    }
    let target_base = 0x6000_0000u32;
    let slide = target_base
        .checked_sub(original_base)
        .ok_or_else(|| invalid("cache base exceeds relocation range"))?;
    target_base
        .checked_add(span)
        .ok_or_else(|| invalid("relocated cache exceeds guest space"))?;
    let locations = index.rebase_locations(&mut source)?;
    let mut imports_by_address = HashMap::<u32, String>::new();
    let mut all_layouts = Vec::new();
    let mut seen_headers = HashSet::new();
    for image in &index.images {
        // Shared-cache aliases have different install names but identical
        // headers and static objects. Register that physical image only once.
        if !seen_headers.insert(image.address) {
            continue;
        }
        let layout = index.layout(&mut source, &image.path)?;
        if !selected.contains_key(&image.address) {
            let mut exports: Vec<_> = layout.exports.iter().collect();
            exports.sort_by_key(|(name, _)| *name);
            for (name, value) in exports {
                if let ExportValue::Address { value, flags, .. } = value {
                    // Absolute exports do not move. Keep data exports without
                    // a host counterpart in their original guest storage.
                    if flags & 3 != 2 && host_symbol(name) {
                        imports_by_address
                            .entry(*value)
                            .or_insert_with(|| name.clone());
                    }
                }
            }
        }
        all_layouts.push(layout);
    }
    mem.map_cache_file(&source, target_base, span)?;
    // Slide pointer words. Original function bodies are not translated or
    // compiled. The source file is read-only and the mapping is MAP_PRIVATE.
    for &address in &locations {
        let pointer = Ptr::<u32, true>::from_bits(address + slide);
        let value = mem.read(pointer);
        if value >= original_base && value - original_base < span {
            mem.write(pointer, value + slide);
        }
    }
    let mut bins = Vec::new();
    let mut constant_strings = Vec::new();
    // Every CF constant string referenced from cached metadata must be known
    // to the guest ObjC runtime, even when its owning image uses host APIs.
    for layout in all_layouts {
        let Some(original) = selected.remove(&layout.image.address) else {
            let strings: Vec<_> = layout
                .sections
                .iter()
                .filter(|s| s.name == "__cfstring")
                .map(|s| section(s, slide))
                .collect();
            if !strings.is_empty() {
                let mut bin = blank(format!("{} [constant strings]", layout.image.path));
                bin.sections = strings;
                constant_strings.push(bin)
            }
            continue;
        };
        let mut bin = blank(original.image.path.clone());
        bin.text_base = original.image.address + slide;
        bin.dynamic_libraries = original.dependencies;
        bin.sections = original
            .sections
            .iter()
            .map(|s| section(s, slide))
            .collect();
        for source_section in original
            .sections
            .iter()
            .filter(|section| section.flags & 0xff == 8)
        {
            if !matches!(source_section.reserved2, 12 | 16) {
                return Err(invalid("unsupported original ARM32 import-stub encoding"));
            }
            let stubs: Vec<_> = original
                .stubs
                .iter()
                .filter(|stub| {
                    stub.address >= source_section.address
                        && stub.address - source_section.address < source_section.size
                })
                .collect();
            if stubs
                .iter()
                .any(|stub| stub.symbol.as_deref().map_or(true, str::is_empty))
            {
                return Err(invalid(
                    "original framework import stub has no symbol identity",
                ));
            }
            let target = bin
                .sections
                .iter_mut()
                .find(|section| section.addr == source_section.address + slide)
                .unwrap();
            target.type_ = SectionType::SymbolStubs;
            target.dyld_indirect_symbol_info = Some(DyldIndirectSymbolInfo {
                entry_size: source_section.reserved2,
                indirect_undef_symbols: stubs.iter().map(|stub| stub.symbol.clone()).collect(),
            });
            for stub in stubs {
                // The cache optimizer replaces normal lazy pointers with a
                // relative branch to the old libobjc/libSystem. Restore a
                // normal linker stub so the existing dyld path can select a
                // modern host API or an actual selected guest export.
                restore_import_stub(mem, stub.address + slide, stub.size)?;
            }
        }
        bin.last_segment_end = bin
            .sections
            .iter()
            .map(|s| s.addr + s.size)
            .max()
            .unwrap_or(bin.text_base);
        for (name, value) in original.exports {
            if let ExportValue::Address { value, flags, .. } = value {
                let value = if flags & 3 == 2 { value } else { value + slide };
                bin.exported_symbols.insert(name.clone(), value);
                bin.dynamic_exports.insert(name, value);
            }
        }
        for &address in &locations {
            if !original
                .sections
                .iter()
                .any(|s| address >= s.address && address - s.address < s.size)
            {
                continue;
            }
            let pointer = Ptr::<u32, true>::from_bits(address + slide);
            let value = mem.read(pointer);
            let Some(unslid) = value.checked_sub(slide) else {
                continue;
            };
            if let Some(symbol) = imports_by_address.get(&unslid) {
                // A prebound address is not an addend. The ordinary linker
                // must receive zero here to avoid adding the old address twice.
                mem.write(pointer, 0u32);
                bin.external_relocations
                    .push((address + slide, symbol.clone()));
            }
        }
        log!("[CACHED-FRAMEWORK] original {}: {} classes-section bytes, {} reconstructed host imports; UI compatibility is not established",bin.name,original.sections.iter().filter(|s|s.name=="__objc_classlist").map(|s|s.size).sum::<u32>(),bin.external_relocations.len());
        bins.push(bin);
    }
    Ok(ImageSet {
        images: bins,
        constant_strings,
    })
}
