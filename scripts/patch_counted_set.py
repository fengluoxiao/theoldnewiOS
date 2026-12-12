"""Expose counted collection primitives to every Foundation client."""


def apply(root, replace_once):
    path=root/'src/frameworks/foundation.rs'
    replace_once(path,'pub mod ns_set;','pub mod ns_set;\npub(crate) mod oldnewios_counted_set;')
    replace_once(path,'        ns_set::CLASSES,','        ns_set::CLASSES,\n        oldnewios_counted_set::CLASSES,')
