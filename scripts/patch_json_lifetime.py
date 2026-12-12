"""Return JSON graphs with one autorelease and balanced leaf ownership."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_json_serialization.rs'
    replace_once(path, '    autorelease(env, result)\n}', '''    // Containers and numeric leaves already carry a single autorelease.
    // A caller retaining the root must own its graph across pool drains.
    result
}''')
    replace_once(path, '                Ok(from_rust_string(env, s))', '''                let value = from_rust_string(env, s);
                Ok(autorelease(env, value))''')
