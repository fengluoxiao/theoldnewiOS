#![allow(dead_code)]
#[path = "../../../runtime/src/libc/glob/pattern.rs"]
mod pattern;

#[cfg(test)]
mod tests {
    use super::pattern::*;
    use std::collections::HashMap;
    struct FakeFs {
        nodes: HashMap<String, bool>,
        errors: Vec<(String, i32)>,
        stop: bool,
    }
    impl FakeFs {
        fn new() -> Self {
            Self {
                nodes: [
                    ("/", true),
                    ("/data", true),
                    ("/data/sub", true),
                    ("/data/z.png", false),
                    ("/data/a.png", false),
                    ("/data/.hidden.png", false),
                    ("/data/a*.txt", false),
                    ("/data/sub/b.png", false),
                    ("data", true),
                    ("data/a.png", false),
                ]
                .into_iter()
                .map(|(p, d)| (p.to_owned(), d))
                .collect(),
                errors: Vec::new(),
                stop: false,
            }
        }
    }
    impl Filesystem for FakeFs {
        fn kind(&mut self, p: &str) -> Option<bool> {
            self.nodes.get(p).copied()
        }
        fn entries(&mut self, p: &str) -> Result<Vec<(String, bool)>, i32> {
            if p == "/data/sub" {
                return Err(13);
            }
            let prefix = if p.ends_with('/') {
                p.to_owned()
            } else {
                format!("{p}/")
            };
            let mut entries: Vec<_> = self
                .nodes
                .iter()
                .filter_map(|(path, kind)| {
                    path.strip_prefix(&prefix)
                        .filter(|name| !name.is_empty() && !name.contains('/'))
                        .map(|name| (name.to_owned(), *kind))
                })
                .collect();
            entries.sort_by(|a, b| b.0.cmp(&a.0));
            Ok(entries)
        }
        fn error(&mut self, p: &str, errno: i32) -> bool {
            self.errors.push((p.to_owned(), errno));
            self.stop
        }
    }
    #[test]
    fn sorted_marked_matches_hide_dotfiles() {
        let result = expand(&mut FakeFs::new(), "/data/*", MARK).unwrap();
        assert_eq!(
            result.paths,
            ["/data/a*.txt", "/data/a.png", "/data/sub/", "/data/z.png"]
        );
        assert_eq!(result.actual_count, 4);
        assert!(result.magic);
    }
    #[test]
    fn relative_question_and_range_patterns() {
        assert_eq!(
            expand(&mut FakeFs::new(), "data/?.png", 0).unwrap().paths,
            ["data/a.png"]
        );
        assert_eq!(
            expand(&mut FakeFs::new(), "/data/[a-y].png", 0)
                .unwrap()
                .paths,
            ["/data/a.png"]
        );
        assert_eq!(
            expand(&mut FakeFs::new(), "/data/.*", 0).unwrap().paths,
            ["/data/.hidden.png"]
        );
    }
    #[test]
    fn escaped_wildcards_remain_literal() {
        let result = expand(&mut FakeFs::new(), r"/data/a\*.txt", 0).unwrap();
        assert_eq!(result.paths, ["/data/a*.txt"]);
        assert!(!result.magic);
        assert_eq!(
            expand(&mut FakeFs::new(), r"/data/a\*.txt", NOESCAPE).err(),
            Some(NOMATCH)
        );
    }
    #[test]
    fn directory_errors_continue_or_abort_as_requested() {
        let mut fs = FakeFs::new();
        assert_eq!(expand(&mut fs, "/data/*/*.png", 0).err(), Some(NOMATCH));
        assert_eq!(fs.errors, [("/data/sub".to_owned(), 13)]);
        fs.stop = true;
        assert_eq!(expand(&mut fs, "/data/*/*.png", 0).err(), Some(ABORTED));
        fs.stop = false;
        assert_eq!(expand(&mut fs, "/data/*/*.png", ERR).err(), Some(ABORTED));
    }
    #[test]
    fn nocheck_nosort_and_directory_suffix() {
        let result = expand(&mut FakeFs::new(), "/data/missing", NOCHECK).unwrap();
        assert_eq!(result.paths, ["/data/missing"]);
        assert_eq!(result.actual_count, 0);
        assert_eq!(
            expand(&mut FakeFs::new(), "/data/*.png", NOSORT)
                .unwrap()
                .paths,
            ["/data/z.png", "/data/a.png"]
        );
        assert_eq!(
            expand(&mut FakeFs::new(), "/data/*/", 0).unwrap().paths,
            ["/data/sub/"]
        );
        assert_eq!(
            expand(&mut FakeFs::new(), "/data/*", 0x40).err(),
            Some(NOSYS)
        );
    }
}
