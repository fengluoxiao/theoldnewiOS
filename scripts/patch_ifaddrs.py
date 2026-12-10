"""Attach owned ARM32 network-interface snapshots to the runtime lifetime."""


def apply(root, replace_once):
    replace_once(root/'src/libc.rs','    malloc: malloc::State,',
                 '    ifaddrs: ifaddrs::State,\n    malloc: malloc::State,')
