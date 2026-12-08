//! Execute the bundled ARMv7 C++ iterator implementation against independent
//! ordered-tree fixtures. This is CPU evidence only, not an iOS game test.
use oldnewios_cpu_tests::{
    abi::GuestFunction,
    cpu::{Cpu, CpuState},
    mem::Mem,
};

fn u32_at(b: &[u8], offset: usize) -> u32 {
    u32::from_le_bytes(b[offset..offset + 4].try_into().unwrap())
}

fn implementation(symbol: &str) -> Vec<u8> {
    let fat = include_bytes!("../../../engine/touchHLE_dylibs/libstdc++.6.0.9.dylib");
    let count = u32::from_be_bytes(fat[4..8].try_into().unwrap()) as usize;
    let arch = (0..count)
        .map(|i| 8 + i * 20)
        .find(|&p| u32::from_be_bytes(fat[p + 4..p + 8].try_into().unwrap()) & 255 == 9)
        .unwrap();
    let start = u32::from_be_bytes(fat[arch + 8..arch + 12].try_into().unwrap()) as usize;
    let b = &fat[start..];
    let mut commands = 28;
    let mut address = None;
    let mut segments = Vec::new();
    for _ in 0..u32_at(b, 16) {
        match u32_at(b, commands) {
            1 => segments.push((
                u32_at(b, commands + 24),
                u32_at(b, commands + 32),
                u32_at(b, commands + 36),
            )),
            2 => {
                let symoff = u32_at(b, commands + 8) as usize;
                let stroff = u32_at(b, commands + 16) as usize;
                for i in 0..u32_at(b, commands + 12) as usize {
                    let p = symoff + i * 12;
                    let name = &b[stroff + u32_at(b, p) as usize..];
                    if name.starts_with(symbol.as_bytes()) && name[symbol.len()] == 0 {
                        address = Some(u32_at(b, p + 8));
                    }
                }
            }
            _ => {}
        }
        commands += u32_at(b, commands + 4) as usize;
    }
    let address = address.unwrap();
    let (va, file, _) = segments
        .into_iter()
        .find(|&(va, _, size)| va <= address && address < va + size)
        .unwrap();
    b[(file + address - va) as usize..(file + address - va + 64) as usize].to_vec()
}

const HEADER: u32 = 0x6000;
fn node(i: usize) -> u32 {
    0x6100 + i as u32 * 32
}
fn put(mem: &mut Mem, at: u32, value: u32) {
    mem.load(at as usize, &value.to_le_bytes());
}

fn insert(
    mem: &mut Mem,
    parents: &mut [Option<usize>],
    children: &mut [[Option<usize>; 2]],
    root: usize,
    i: usize,
) {
    let mut at = root;
    loop {
        let side = usize::from(i > at);
        if let Some(next) = children[at][side] {
            at = next;
        } else {
            children[at][side] = Some(i);
            parents[i] = Some(at);
            put(mem, node(at) + 8 + side as u32 * 4, node(i));
            put(mem, node(i) + 4, node(at));
            return;
        }
    }
}

#[test]
fn bundled_tree_iterators_preserve_nodes_and_callee_saved_registers() {
    let increment = implementation("__ZSt18_Rb_tree_incrementPSt18_Rb_tree_node_base");
    let decrement = implementation("__ZSt18_Rb_tree_decrementPSt18_Rb_tree_node_base");
    for order in [
        vec![3, 1, 5, 0, 2, 4, 6],
        vec![0, 1, 2, 3, 4, 5, 6],
        vec![6, 5, 4, 3, 2, 1, 0],
    ] {
        let mut mem = Mem::new();
        // Padding/payload canaries also catch a wrong load/store width or offset.
        mem.load(HEADER as usize, &[0xa5; 0x200]);
        for i in 0..7 {
            for field in 0..4 {
                put(&mut mem, node(i) + field * 4, u32::from(field == 0));
            }
        }
        let root = order[0];
        let mut parents = [None; 7];
        let mut children = [[None; 2]; 7];
        put(&mut mem, node(root) + 4, HEADER);
        for &i in &order[1..] {
            insert(&mut mem, &mut parents, &mut children, root, i);
        }
        for (field, value) in [0, node(root), node(0), node(6)].into_iter().enumerate() {
            put(&mut mem, HEADER + field as u32 * 4, value);
        }
        let expected_memory = mem.bytes[HEADER as usize..0x6200].to_vec();
        for backwards in [false, true] {
            let code = if backwards { &decrement } else { &increment };
            mem.load(0x1000, code);
            mem.load(0x2000, &[7, 0xdf]); // Thumb SVC return sentinel
            let inputs: Vec<u32> = if backwards {
                (1..7).map(node).chain([HEADER]).collect()
            } else {
                (0..7).map(node).collect()
            };
            for input in inputs {
                let mut cpu = Cpu::new(Some(&mut mem));
                cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001));
                cpu.regs_mut()[0] = input;
                for r in 4..=12 {
                    cpu.regs_mut()[r] = 0x12340000 + r as u32;
                }
                cpu.regs_mut()[13] = 0xe000;
                cpu.regs_mut()[14] = 0x2001;
                let mut budget = 200;
                assert!(matches!(
                    cpu.run_or_step(&mut mem, Some(&mut budget)),
                    CpuState::Svc(7)
                ));
                let expected = if backwards {
                    if input == HEADER {
                        node(6)
                    } else {
                        input - 32
                    }
                } else if input == node(6) {
                    HEADER
                } else {
                    input + 32
                };
                assert_eq!(
                    cpu.regs()[0],
                    expected,
                    "order={order:?} backwards={backwards} input={input:x}"
                );
                for r in 4..=12 {
                    assert_eq!(cpu.regs()[r], 0x12340000 + r as u32);
                }
                assert_eq!(cpu.regs()[13], 0xe000);
                assert_eq!(&mem.bytes[HEADER as usize..0x6200], &expected_memory);
            }
        }
    }
}
