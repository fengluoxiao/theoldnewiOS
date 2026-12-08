/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Reconcile a completed host unlink with the guest directory, including races.
use super::FsError;
use std::{collections::HashMap, io};

pub(super) fn finish_remove<T>(children: &mut HashMap<String,T>, name: &str, result: io::Result<()>) -> Result<(),FsError> {
    match result {
        Ok(()) => { children.remove(name); Ok(()) }
        Err(error) => {
            let kind=error.kind();
            if kind==io::ErrorKind::NotFound {
                // A host alias/race can remove the backing file first. Keep
                // ENOENT observable to the app, but don't retain a ghost node.
                children.remove(name);
            }
            Err(match kind {
                io::ErrorKind::NotFound => FsError::DoesNotExist,
                io::ErrorKind::DirectoryNotEmpty => FsError::DirectoryNotEmpty,
                io::ErrorKind::NotADirectory => FsError::InvalidParentDir,
                io::ErrorKind::AlreadyExists => FsError::AlreadyExist,
                _ => FsError::AccessDenied,
            })
        }
    }
}
