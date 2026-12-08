"""Replace single-mask assertions and empty exception-port stubs with state."""


def apply(root, replace_once):
    path=root/'src/libc/mach/arm/task.rs'
    source=path.read_text(encoding='utf-8')
    start=source.index('// Our internal type, Mach just uses int.')
    end=source.index('pub const FUNCTIONS:',start)
    source=source[:start]+'''mod exception_ports;
mod registration;
use registration::{task_get_exception_ports, task_set_exception_ports, task_swap_exception_ports};
#[derive(Default)]
pub struct State { exceptions: exception_ports::Table }

'''+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path,'    export_c_func!(task_threads(_, _, _)),',
                 '    export_c_func!(task_threads(_, _, _)),\n    export_c_func!(task_get_exception_ports(_, _, _, _, _, _, _)),')
    replace_once(root/'src/libc.rs','    mach_vm: mach::vm_map::State,',
                 '    mach_vm: mach::vm_map::State,\n    mach_task: mach::arm::task::State,')
