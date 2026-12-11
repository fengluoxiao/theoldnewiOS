/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Image registration is separate from inheritance layout: a superclass may
//! live in another image, including one loaded after its subclass.
use super::*;

impl ObjC {
    /// Publish real class addresses before import linking. This prevents an
    /// import in an earlier image from creating a second placeholder class.
    pub(crate) fn predeclare_bin_classes(&mut self, bin: &MachO, mem: &Mem) {
        let Some(list) = bin.get_section("__objc_classlist") else {
            return;
        };
        assert_eq!(list.size % 4, 0, "misaligned Objective-C class list");
        let base: ConstPtr<Class> = Ptr::from_bits(list.addr);
        for index in 0..list.size / 4 {
            let class = mem.read(base + index);
            let class_t { data, .. } = mem.read(class.cast());
            let class_rw_t { name, .. } = mem.read(data);
            if let Ok(name) = mem.cstr_at_utf8(name) {
                // A malformed name still goes through the existing metadata
                // diagnostic path when its definition is registered.
                if !name.is_empty() {
                    self.classes.entry(name.to_owned()).or_insert(class);
                }
            }
        }
    }

    pub(crate) fn register_bins_classes(
        &mut self,
        bundle: &bundle::Bundle,
        bins: &[MachO],
        mem: &mut Mem,
    ) {
        let has_definitions = bins
            .iter()
            .any(|bin| bin.get_section("__objc_classlist").is_some());
        for bin in bins {
            self.register_image_class_definitions(bundle, bin, mem);
        }
        if has_definitions {
            self.reconcile_image_classes(mem);
        }
    }

    /// Retain single-image entry points for dynamically loaded definitions.
    pub fn register_bin_classes(&mut self, bundle: &bundle::Bundle, bin: &MachO, mem: &mut Mem) {
        self.predeclare_bin_classes(bin, mem);
        self.register_bins_classes(bundle, std::slice::from_ref(bin), mem);
    }
}
