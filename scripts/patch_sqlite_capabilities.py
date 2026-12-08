"""Expose real native SQLite capabilities through the shared guest API."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/libsqlite3.rs'
    replace_once(path, 'use rusqlite::Connection;',
                 'use rusqlite::Connection;\npub(crate) mod oldnewios_capabilities;')
    replace_once(path, '    function_exports: &[FUNCTIONS],',
                 '    function_exports: &[FUNCTIONS, oldnewios_capabilities::FUNCTIONS],')
