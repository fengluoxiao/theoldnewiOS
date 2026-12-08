//! Registration state only; no guest execution or exception-message delivery.
#[path="../../../runtime/src/libc/mach/arm/task/exception_ports.rs"]
pub mod ports;
#[cfg(test)]
mod tests {
    use super::ports::*;
    #[test]
    fn multi_exception_masks_include_unregistered_default_actions() {
        let mut table=Table::default();
        assert_eq!(table.get(78,32),vec![(78,Action::default())]);
        let handler=Action{port:0x100,behavior:0x80000001u32 as i32,flavor:1};
        assert!(valid(78,Some(handler)));
        table.set(78,handler);
        assert_eq!(table.get(VALID_MASK,32),vec![(78,handler),(VALID_MASK&!78,Action::default())]);
    }
    #[test]
    fn swap_returns_previous_mask_groups_and_preserves_unselected_actions() {
        let mut table=Table::default();
        let a=Action{port:0x100,behavior:1,flavor:1};
        let b=Action{port:0x104,behavior:3,flavor:3};
        table.set(2|8,a);table.set(4,b);
        let old=table.swap(2|4|8|64,32,Action::default());
        assert_eq!(old,vec![(2|8,a),(4,b),(64,Action::default())]);
        assert_eq!(table.get(2|4|8|64,32),vec![(2|4|8|64,Action::default())]);
    }
    #[test]
    fn xnu_get_and_swap_honor_capacity_including_zero_capacity() {
        let mut table=Table::default();let a=Action{port:0x100,behavior:1,flavor:1};
        table.set(2|8,a);
        assert_eq!(table.get(2|4|8,1),vec![(2|8,a)]);
        assert!(table.swap(78,0,Action::default()).is_empty());
        assert_eq!(table.get(2,1),vec![(2,a)]);
        // XNU swap stops iterating as soon as the output-group capacity fills.
        assert_eq!(table.swap(2|8,1,Action::default()),vec![(2,a)]);
        assert_eq!(table.get(8,1),vec![(8,a)]);
    }
    #[test]
    fn invalid_arguments_are_not_accepted_as_exception_registrations() {
        let a=Action{port:0x100,behavior:1,flavor:1};
        assert!(!valid(1,Some(a)));assert!(!valid(1<<31,Some(a)));
        for behavior in [0,4,-1] {assert!(!valid(2,Some(Action{behavior,..a})));}
        assert!(!valid(2,Some(Action{port:u32::MAX,..a})));
        assert!(valid(78,Some(Action{port:0,behavior:0,flavor:0})));
    }
}
