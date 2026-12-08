"""Expose real native SQLite capabilities through the shared guest API."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/libsqlite3.rs'
    replace_once(path, 'use rusqlite::Connection;',
                 'use rusqlite::Connection;\npub(crate) mod oldnewios_capabilities;')
    replace_once(path, '    function_exports: &[FUNCTIONS],',
                 '    function_exports: &[FUNCTIONS, oldnewios_capabilities::FUNCTIONS],')
    replace_once(path, '    bindings: HashMap<usize, BindValue>,', '''    bindings: HashMap<usize, BindValue>,
    parameter_names: Vec<Option<String>>,
    parameter_name_ptrs: HashMap<i32, u32>,''')
    replace_once(path, '''        let ok = conn.prepare(&sql).is_ok();
        ok''', '''        let metadata = match conn.prepare(&sql) {
            Ok(statement) => Some((1..=statement.parameter_count())
                .map(|index| statement.parameter_name(index).map(str::to_owned))
                .collect::<Vec<_>>()),
            Err(_) => None,
        };
        metadata''')
    replace_once(path, '    if !valid {', '    if valid.is_none() {')
    replace_once(path, '            bindings: HashMap::new(),', '''            bindings: HashMap::new(),
            parameter_names: valid.unwrap(),
            parameter_name_ptrs: HashMap::new(),''')
    replace_once(path, '''pub fn sqlite3_finalize(_env: &mut Environment, stmt_handle: u32) -> u32 {
    let mut stmts = SQLITE_STATEMENTS.lock().unwrap();
    if stmts.remove(&stmt_handle).is_some() {''', '''pub fn sqlite3_finalize(env: &mut Environment, stmt_handle: u32) -> u32 {
    let removed = SQLITE_STATEMENTS.lock().unwrap().remove(&stmt_handle);
    if let Some(entry) = removed {
        // SQLite owns these strings until the statement is finalized.
        for pointer in entry.parameter_name_ptrs.values().chain(entry.column_name_ptrs.values()) {
            env.mem.free(MutPtr::<u8>::from_bits(*pointer).cast());
        }''')
