//! Actual interpreter/dyld execution through reconstructed cache import stubs.
pub(crate) fn ci_verify_cache_imports(env: &mut crate::Environment) {
    use crate::{
        abi::{CallFromHost, GuestFunction},
        mach_o::{DyldIndirectSymbolInfo, MachO, Section, SectionType},
        mem::Ptr,
    };
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    for stride in [12u32, 16] {
        let page = env.mem.alloc(4096);
        let address = page.to_bits();
        for offset in [0, stride] {
            crate::mach_o::cached_images::restore_import_stub(
                &mut env.mem,
                address + offset,
                stride,
            )
            .unwrap();
        }
        let guest = address + 1024;
        env.mem
            .write(Ptr::<u32, true>::from_bits(guest), 0xe3a0002au32);
        env.mem
            .write(Ptr::<u32, true>::from_bits(guest + 4), 0xe12fff1eu32);
        let image = MachO {
            name: format!("CacheImportStride{stride}"),
            dynamic_libraries: vec![],
            sections: vec![Section {
                name: "__stubs".into(),
                addr: address,
                size: stride * 2,
                type_: SectionType::SymbolStubs,
                dyld_indirect_symbol_info: Some(DyldIndirectSymbolInfo {
                    entry_size: stride,
                    indirect_undef_symbols: vec![
                        Some("_abs".into()),
                        Some("_OldNewIOSCacheGuestFunction".into()),
                    ],
                }),
            }],
            exported_symbols: std::collections::HashMap::from([(
                "_OldNewIOSCacheGuestFunction".into(),
                guest,
            )]),
            dynamic_exports: Default::default(),
            external_relocations: vec![],
            entry_point_pc: None,
            entry_point_is_lc_main: false,
            last_segment_end: address + 4096,
            text_base: address,
        };
        let index = env.bins.len();
        env.bins.push(image);
        crate::dyld::ci_prepare_cache_imports(env, index);
        let host = GuestFunction::from_addr_with_thumb_bit(address);
        let result: i32 = host.call_from_host(env, (-71i32,));
        assert_eq!(result, 71);
        // Execute again after lazy linking: both routes must preserve LR and
        // the PIC/absolute pointer cell, rather than only returning once.
        let result: i32 = host.call_from_host(env, (-73i32,));
        assert_eq!(result, 73);
        let original = GuestFunction::from_addr_with_thumb_bit(address + stride);
        let result: i32 = original.call_from_host(env, ());
        assert_eq!(result, 42);
        let result: i32 = original.call_from_host(env, ());
        assert_eq!(result, 42);
        env.bins.pop();
        env.mem.free(page);
    }
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-CACHE-IMPORT-TEST] native iOS27 reconstructed 12-byte absolute and 16-byte PIC imports execute real host APIs and interpreted guest exports before/after lazy binding; original Music UI not certified");
}
