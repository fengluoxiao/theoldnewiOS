//! Compare the public capability API with an actual SQL query on iOS27.
use crate::{Environment, abi::CallFromHost, mem::ConstPtr};
use crate::frameworks::libsqlite3 as sqlite;

fn scalar(env: &mut Environment, symbol: &str, argument: Option<ConstPtr<u8>>) -> i32 {
    let function = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, symbol).unwrap();
    match argument {
        Some(value) => function.call_from_host(env, (value,)),
        None => function.call_from_host(env, ()),
    }
}

pub fn run(env: &mut Environment) {
    let registers = *env.cpu.regs(); let cpsr = env.cpu.cpsr();
    assert_eq!(scalar(env, "_sqlite3_initialize", None), 0);
    assert_eq!(scalar(env, "_sqlite3_initialize", None), 0);
    let mode = scalar(env, "_sqlite3_threadsafe", None);
    assert!((0..=2).contains(&mode));
    assert_eq!(scalar(env, "_sqlite3_compileoption_used", Some(ConstPtr::null())), 0);
    let name = env.mem.alloc_and_write_cstr(b"THREADSAFE");
    let compiled = scalar(env, "_sqlite3_compileoption_used", Some(name.cast_const()));
    let missing = env.mem.alloc_and_write_cstr(b"OLDNEWIOS_NONEXISTENT_OPTION");
    assert_eq!(scalar(env, "_sqlite3_compileoption_used", Some(missing.cast_const())), 0);
    let memory = env.mem.alloc_and_write_cstr(b":memory:");
    let database = env.mem.alloc_and_write(0u32);
    assert_eq!(sqlite::sqlite3_open(env, memory.to_bits(), database.to_bits()), 0);
    let database_handle = env.mem.read(database);
    let query = env.mem.alloc_and_write_cstr(b"SELECT sqlite_compileoption_used('THREADSAFE'), sqlite_compileoption_used('THREADSAFE=1'), sqlite_version(), 42;");
    let statement = env.mem.alloc_and_write(0u32);
    assert_eq!(sqlite::sqlite3_prepare_v2(env, database_handle, query.to_bits(), -1, statement.to_bits(), 0), 0);
    let statement_handle = env.mem.read(statement);
    assert_eq!(sqlite::sqlite3_step(env, statement_handle), 100);
    assert_eq!(sqlite::sqlite3_column_int(env, statement_handle, 0), compiled);
    assert_eq!(sqlite::sqlite3_column_int(env, statement_handle, 1), i32::from(mode == 1));
    assert_eq!(sqlite::sqlite3_column_int(env, statement_handle, 3), 42);
    let version = sqlite::sqlite3_column_text(env, statement_handle, 2);
    let version = env.mem.cstr_at_utf8(ConstPtr::from_bits(version)).unwrap().to_owned();
    let parts: Vec<i32> = version.split('.').map(|part| part.parse().unwrap()).collect();
    assert_eq!(scalar(env, "_sqlite3_libversion_number", None), parts[0] * 1_000_000 + parts[1] * 1_000 + parts[2]);
    assert_eq!(sqlite::sqlite3_finalize(env, statement_handle), 0);
    assert_eq!(sqlite::sqlite3_close(env, database_handle), 0);
    for pointer in [name, missing, memory, query] { env.mem.free(pointer.cast()); }
    env.mem.free(database.cast()); env.mem.free(statement.cast());
    env.cpu.regs_mut().copy_from_slice(&registers); env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-SQLITE-CAPABILITY-TEST] native iOS27 initialization, compile options and thread mode agree with actual SQL engine queries");
}
