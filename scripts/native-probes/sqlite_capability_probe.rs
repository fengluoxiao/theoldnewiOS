//! Compare the public capability API with an actual SQL query on iOS27.
use crate::frameworks::libsqlite3 as sqlite;
use crate::{abi::CallFromHost, mem::ConstPtr, Environment};

fn parameter_metadata(env: &mut Environment, database: u32) {
    let count = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_sqlite3_bind_parameter_count")
        .unwrap();
    let name = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_sqlite3_bind_parameter_name")
        .unwrap();
    let index = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_sqlite3_bind_parameter_index")
        .unwrap();
    // SQLite numbers ?NNN sparsely, shares repeated names, and ignores SQL
    // literals/comments. Exercise the engine parser rather than a token scan.
    let sql = env.mem.alloc_and_write_cstr(
        b"SELECT ?5, :same, :same, ?, @other, $last, ':ignored ?99' /* ?100 */",
    );
    let output = env.mem.alloc_and_write(0u32);
    assert_eq!(
        sqlite::sqlite3_prepare_v2(env, database, sql.to_bits(), -1, output.to_bits(), 0),
        0
    );
    let statement = env.mem.read(output);
    let actual: i32 = count.call_from_host(env, (statement,));
    assert_eq!(actual, 9);
    let no_statement: i32 = count.call_from_host(env, (0u32,));
    assert_eq!(no_statement, 0);
    let expected = [(5, "?5"), (6, ":same"), (8, "@other"), (9, "$last")];
    let mut pointers = Vec::new();
    for (parameter, expected) in expected {
        let pointer: ConstPtr<u8> = name.call_from_host(env, (statement, parameter));
        assert!(!pointer.is_null());
        assert_eq!(env.mem.cstr_at_utf8(pointer).unwrap(), expected);
        let again: ConstPtr<u8> = name.call_from_host(env, (statement, parameter));
        assert_eq!(again.to_bits(), pointer.to_bits());
        let found: i32 = index.call_from_host(env, (statement, pointer));
        assert_eq!(found, parameter);
        pointers.push((parameter, pointer.to_bits()));
    }
    for invalid_or_anonymous in [-1i32, 0, 1, 4, 7, 10] {
        let pointer: ConstPtr<u8> = name.call_from_host(env, (statement, invalid_or_anonymous));
        assert!(pointer.is_null());
    }
    let unknown = env.mem.alloc_and_write_cstr(b":missing");
    let missing: i32 = index.call_from_host(env, (statement, unknown.cast_const()));
    assert_eq!(missing, 0);
    let null_name: i32 = index.call_from_host(env, (statement, ConstPtr::<u8>::null()));
    assert_eq!(null_name, 0);
    assert_eq!(sqlite::sqlite3_bind_int(env, statement, 5, 55), 0);
    assert_eq!(sqlite::sqlite3_bind_int(env, statement, 6, 66), 0);
    assert_eq!(sqlite::sqlite3_bind_int(env, statement, 7, 77), 0);
    assert_eq!(sqlite::sqlite3_step(env, statement), 100);
    for (column, value) in [(0, 55), (1, 66), (2, 66), (3, 77)] {
        assert_eq!(sqlite::sqlite3_column_int(env, statement, column), value);
    }
    assert_eq!(sqlite::sqlite3_reset(env, statement), 0);
    assert_eq!(sqlite::sqlite3_clear_bindings(env, statement), 0);
    for (parameter, expected_pointer) in pointers {
        let pointer: ConstPtr<u8> = name.call_from_host(env, (statement, parameter));
        assert_eq!(pointer.to_bits(), expected_pointer);
    }
    assert_eq!(sqlite::sqlite3_finalize(env, statement), 0);
    let finalized: i32 = count.call_from_host(env, (statement,));
    assert_eq!(finalized, 0);
    env.mem.free(sql.cast());
    env.mem.free(output.cast());
    env.mem.free(unknown.cast());
    eprintln!("[CI-SQLITE-PARAMETER-TEST] native iOS27 sparse, repeated, named and anonymous parameters; stable guest names; SQL bindings verified");
}

fn scalar(env: &mut Environment, symbol: &str, argument: Option<ConstPtr<u8>>) -> i32 {
    let function = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, symbol)
        .unwrap();
    match argument {
        Some(value) => function.call_from_host(env, (value,)),
        None => function.call_from_host(env, ()),
    }
}

pub fn run(env: &mut Environment) {
    let registers = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    assert_eq!(scalar(env, "_sqlite3_initialize", None), 0);
    assert_eq!(scalar(env, "_sqlite3_initialize", None), 0);
    let mode = scalar(env, "_sqlite3_threadsafe", None);
    assert!((0..=2).contains(&mode));
    assert_eq!(
        scalar(env, "_sqlite3_compileoption_used", Some(ConstPtr::null())),
        0
    );
    let name = env.mem.alloc_and_write_cstr(b"THREADSAFE");
    let compiled = scalar(env, "_sqlite3_compileoption_used", Some(name.cast_const()));
    let missing = env
        .mem
        .alloc_and_write_cstr(b"OLDNEWIOS_NONEXISTENT_OPTION");
    assert_eq!(
        scalar(
            env,
            "_sqlite3_compileoption_used",
            Some(missing.cast_const())
        ),
        0
    );
    let memory = env.mem.alloc_and_write_cstr(b":memory:");
    let database = env.mem.alloc_and_write(0u32);
    assert_eq!(
        sqlite::sqlite3_open(env, memory.to_bits(), database.to_bits()),
        0
    );
    let database_handle = env.mem.read(database);
    let query = env.mem.alloc_and_write_cstr(b"SELECT sqlite_compileoption_used('THREADSAFE'), sqlite_compileoption_used('THREADSAFE=1'), sqlite_version(), 42;");
    let statement = env.mem.alloc_and_write(0u32);
    assert_eq!(
        sqlite::sqlite3_prepare_v2(
            env,
            database_handle,
            query.to_bits(),
            -1,
            statement.to_bits(),
            0
        ),
        0
    );
    let statement_handle = env.mem.read(statement);
    assert_eq!(sqlite::sqlite3_step(env, statement_handle), 100);
    assert_eq!(
        sqlite::sqlite3_column_int(env, statement_handle, 0),
        compiled
    );
    assert_eq!(
        sqlite::sqlite3_column_int(env, statement_handle, 1),
        i32::from(mode == 1)
    );
    assert_eq!(sqlite::sqlite3_column_int(env, statement_handle, 3), 42);
    let version = sqlite::sqlite3_column_text(env, statement_handle, 2);
    let version = env
        .mem
        .cstr_at_utf8(ConstPtr::from_bits(version))
        .unwrap()
        .to_owned();
    let parts: Vec<i32> = version
        .split('.')
        .map(|part| part.parse().unwrap())
        .collect();
    assert_eq!(
        scalar(env, "_sqlite3_libversion_number", None),
        parts[0] * 1_000_000 + parts[1] * 1_000 + parts[2]
    );
    assert_eq!(sqlite::sqlite3_finalize(env, statement_handle), 0);
    parameter_metadata(env, database_handle);
    assert_eq!(sqlite::sqlite3_close(env, database_handle), 0);
    for pointer in [name, missing, memory, query] {
        env.mem.free(pointer.cast());
    }
    env.mem.free(database.cast());
    env.mem.free(statement.cast());
    env.cpu.regs_mut().copy_from_slice(&registers);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-SQLITE-CAPABILITY-TEST] native iOS27 initialization, compile options and thread mode agree with actual SQL engine queries");
}
