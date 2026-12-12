/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Foundation removes directory contents; POSIX/VFS remove remains nonrecursive.
use crate::{
    fs::{FsError, GuestPath, GuestPathBuf},
    Environment,
};
pub(super) fn remove(env: &mut Environment, path: &GuestPath) -> Result<(), FsError> {
    let mut pending = vec![(GuestPathBuf::from(path), false)];
    while let Some((path, visited)) = pending.pop() {
        if !visited && env.fs.is_dir(&path) {
            let children: Vec<String> = env
                .fs
                .enumerate(&path)
                .map_err(|_| FsError::InvalidParentDir)?
                .map(str::to_owned)
                .collect();
            pending.push((path.clone(), true));
            for child in children {
                pending.push((path.join(child), false));
            }
        } else {
            env.fs.remove(&path)?;
        }
    }
    Ok(())
}
