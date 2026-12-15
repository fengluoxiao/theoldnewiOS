/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! An original image owns its entire framework API. Never fill holes in that
//! image with a second implementation of the same framework.
use super::HostDylib;
use std::collections::HashSet;

#[derive(Clone, Default)]
pub(crate) struct OriginalProviders {
    paths: HashSet<String>,
}

impl OriginalProviders {
    pub(crate) fn from_images<'a>(images: impl IntoIterator<Item = &'a str>) -> Self {
        Self { paths: images.into_iter().map(str::to_owned).collect() }
    }

    pub(crate) fn owns(&self, library: &HostDylib) -> bool {
        self.paths.contains(library.path)
            || library.aliases.iter().any(|path| self.paths.contains(*path))
    }

    pub(crate) fn search<T, F>(
        &self,
        get_exports: F,
        symbol: &str,
    ) -> Option<&'static (&'static str, T)>
    where
        F: Fn(&HostDylib) -> &'static [&'static [(&'static str, T)]],
    {
        super::DYLIB_LIST.iter().copied()
            .filter(|library| !self.owns(library))
            .find_map(|library| super::search_lists(get_exports(library), symbol))
    }
}
