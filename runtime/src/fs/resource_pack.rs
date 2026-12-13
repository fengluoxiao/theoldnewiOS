/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Imported resource trees, shared by every application. Optional ARM32 cache
//! images are interpreted as guest code; never loaded as native host libraries.
use super::{FileLocation, FsNode};
use std::fs;
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};

const MAX_BYTES: u64 = 1024 * 1024 * 1024;
const MAX_FILES: usize = 100_000;

fn relative(name: &str) -> Result<PathBuf, String> {
    if name.is_empty() || name.contains(['\\', ':', '\0']) || name.starts_with('/') {
        return Err("资源包包含无效路径".into());
    }
    let path = Path::new(name);
    if path.components().count() > 64
        || path
            .components()
            .any(|p| !matches!(p, Component::Normal(_)))
    {
        return Err("资源包路径不能包含上级目录".into());
    }
    Ok(path.to_owned())
}

fn copy_file(mut input: impl Read, destination: &Path, remaining: &mut u64) -> Result<(), String> {
    if let Some(parent) = destination.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let mut output = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(destination)
        .map_err(|e| e.to_string())?;
    let size = io::copy(&mut input.by_ref().take(*remaining + 1), &mut output)
        .map_err(|e| e.to_string())?;
    *remaining = remaining
        .checked_sub(size)
        .ok_or("资源包解压后超过允许的大小")?;
    output.flush().map_err(|e| e.to_string())
}

fn copy_directory(
    source: &Path,
    destination: &Path,
    remaining: &mut u64,
    count: &mut usize,
    depth: usize,
    limit: usize,
) -> Result<(), String> {
    if depth > 64 {
        return Err("资源包目录层级过深".into());
    }
    for entry in fs::read_dir(source).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let kind = entry.file_type().map_err(|e| e.to_string())?;
        let name = entry
            .file_name()
            .into_string()
            .map_err(|_| "资源包文件名不是UTF-8")?;
        let name = relative(&name)?;
        *count += 1;
        if *count > limit {
            return Err("资源包文件数量过多".into());
        }
        let target = destination.join(name);
        if kind.is_dir() {
            fs::create_dir(&target).map_err(|e| e.to_string())?;
            copy_directory(&entry.path(), &target, remaining, count, depth + 1, limit)?;
        } else if kind.is_file() {
            copy_file(
                fs::File::open(entry.path()).map_err(|e| e.to_string())?,
                &target,
                remaining,
            )?;
        } else {
            return Err("资源包不支持符号链接或特殊文件".into());
        }
    }
    Ok(())
}

/// The destination must not exist. Failed imports remove only this new tree.
pub fn import_pack(source: &Path, destination: &Path) -> Result<usize, String> {
    import_with_limits(source, destination, MAX_BYTES, MAX_FILES)
}
fn import_with_limits(
    source: &Path,
    destination: &Path,
    bytes: u64,
    files: usize,
) -> Result<usize, String> {
    fs::create_dir(destination).map_err(|e| e.to_string())?;
    let result = (|| {
        let mut remaining = bytes;
        let mut count = 0;
        let kind = fs::symlink_metadata(source)
            .map_err(|e| e.to_string())?
            .file_type();
        if kind.is_dir() {
            copy_directory(source, destination, &mut remaining, &mut count, 0, files)?;
        } else if kind.is_file() {
            let input = fs::File::open(source).map_err(|e| e.to_string())?;
            let mut archive = zip::ZipArchive::new(input).map_err(|e| e.to_string())?;
            if archive.len() > files {
                return Err("资源包文件数量过多".into());
            }
            for i in 0..archive.len() {
                let mut file = archive.by_index(i).map_err(|e| e.to_string())?;
                if file.name().starts_with("__MACOSX/") {
                    continue;
                }
                let path = relative(file.name().trim_end_matches('/'))?;
                let mode = file.unix_mode().unwrap_or(0) & 0o170000;
                if mode != 0 && mode != 0o100000 && mode != 0o040000 {
                    return Err("资源包不支持符号链接或特殊文件".into());
                }
                let target = destination.join(path);
                if file.is_dir() {
                    fs::create_dir_all(target).map_err(|e| e.to_string())?;
                } else {
                    if file.size() > remaining {
                        return Err("资源包解压后超过允许的大小".into());
                    }
                    copy_file(&mut file, &target, &mut remaining)?;
                    count += 1;
                }
            }
        } else {
            return Err("请选择ZIP压缩包或文件夹".into());
        }
        // Keep the original guest absolute-path layout. No application-name rules.
        let node = tree(destination, 0)?;
        let FsNode::Directory { children, .. } = &node else {
            unreachable!()
        };
        if children.is_empty()
            || children
                .keys()
                .any(|name| !matches!(name.as_str(), "Library" | "System" | ".DS_Store"))
        {
            return Err(
                "资源包根目录应包含Library或System/Library，请选择包含这些目录的文件夹".into(),
            );
        }
        if let Some(FsNode::Directory { children, .. }) = children.get("System") {
            if children.keys().any(|name| name != "Library") {
                return Err("System目录只支持Library资源".into());
            }
        }
        if ["Library", "System"]
            .iter()
            .any(|name| matches!(children.get(*name), Some(FsNode::File { .. })))
        {
            return Err("Library和System必须为目录".into());
        }
        if !matches!(children.get("Library"), Some(FsNode::Directory { .. }))
            && !matches!(children.get("System"), Some(FsNode::Directory { children, .. }) if matches!(children.get("Library"), Some(FsNode::Directory { .. })))
        {
            return Err("未找到Library或System/Library资源目录".into());
        }
        Ok(count)
    })();
    if result.is_err() {
        let _ = fs::remove_dir_all(destination);
    }
    result
}

pub const SYSTEM_MANIFEST: &str = "Library/OldNewiOS/SystemResources.plist";
/// A system archive contains multiple isolated firmware resource trees. The
/// manifest records provenance; it does not prove ownership or compatibility.
pub fn system_variants(source: &Path) -> Result<Vec<String>, String> {
    if fs::metadata(source.join(SYSTEM_MANIFEST))
        .map_err(|e| e.to_string())?
        .len()
        > 1024 * 1024
    {
        return Err("系统资源包清单超过1 MB".into());
    }
    let value = plist::Value::from_file(source.join(SYSTEM_MANIFEST))
        .map_err(|_| "缺少系统资源包清单 SystemResources.plist")?;
    let manifest = value.as_dictionary().ok_or("系统资源包清单不是字典")?;
    if manifest
        .get("name")
        .and_then(plist::Value::as_string)
        .is_none_or(|s| s.is_empty())
    {
        return Err("系统资源包缺少名称".into());
    }
    if manifest
        .get("schemaVersion")
        .and_then(plist::Value::as_unsigned_integer)
        != Some(1)
        || manifest.get("kind").and_then(plist::Value::as_string) != Some("system")
    {
        return Err("不支持的系统资源包格式".into());
    }
    let variants = manifest
        .get("variants")
        .and_then(plist::Value::as_array)
        .ok_or("系统资源包没有版本列表")?;
    if variants.is_empty() || variants.len() > 128 {
        return Err("系统资源包版本数量无效".into());
    }
    let mut identifiers = Vec::new();
    for variant in variants {
        let variant = variant.as_dictionary().ok_or("系统资源包版本信息无效")?;
        let text = |name: &str| {
            variant
                .get(name)
                .and_then(plist::Value::as_string)
                .filter(|s| !s.is_empty())
                .ok_or_else(|| format!("系统资源包版本缺少{name}"))
        };
        let identifier = text("identifier")?;
        if identifier.len() > 128
            || !identifier.as_bytes()[0].is_ascii_alphanumeric()
            || !identifier
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'-' | b'_'))
            || matches!(identifier, "." | "..")
            || identifiers.iter().any(|s| s == identifier)
        {
            return Err("系统资源包版本标识无效或重复".into());
        }
        text("osVersion")?;
        text("build")?;
        if !matches!(text("architecture")?, "armv6" | "armv7" | "armv7s") {
            return Err("系统资源包架构应为 ARM32".into());
        }
        let root = source
            .join("Library/OldNewiOS/SystemResources")
            .join(identifier);
        if !root.is_dir()
            || (!root.join("System/Library").is_dir() && !root.join("Library").is_dir())
        {
            return Err(format!("系统资源包版本 {identifier} 缺少资源目录"));
        }
        if root.join("Library/OldNewiOS/ApplicationResources").exists() {
            return Err("应用独占资源应放在单独的应用资源包中".into());
        }
        // Traverse to reject links and special files even on direct folder imports.
        let FsNode::Directory { children, .. } = tree(&root, 0)? else {
            unreachable!()
        };
        if children
            .keys()
            .any(|name| !matches!(name.as_str(), "Library" | "System" | ".DS_Store"))
        {
            return Err("系统版本目录只能包含 Library 或 System".into());
        }
        if let Some(FsNode::Directory {
            children: system, ..
        }) = children.get("System")
        {
            if system.keys().any(|name| name != "Library") {
                return Err("System 目录只支持 Library 资源".into());
            }
        }
        identifiers.push(identifier.to_owned());
    }
    Ok(identifiers)
}
pub fn import_system_pack(source: &Path, destination: &Path) -> Result<usize, String> {
    let count = import_with_limits(source, destination, 8 * MAX_BYTES, 5 * MAX_FILES)?;
    if let Err(error) = system_variants(destination) {
        let _ = fs::remove_dir_all(destination);
        return Err(error);
    }
    Ok(count)
}

/// Mount a second tree additively. Existing files win; a different system
/// library cannot silently replace the selected firmware's copy.
pub(super) fn mount_additions(root: &mut FsNode, source: &Path) -> Result<(), String> {
    fn check(target: &FsNode, source: &FsNode, path: &str) -> Result<(), String> {
        match (target, source) {
            (FsNode::Directory { children: a, .. }, FsNode::Directory { children: b, .. }) => {
                for (name, node) in b {
                    if let Some(existing) = a.get(name) {
                        check(existing, node, &format!("{path}/{name}"))?;
                    }
                }
                Ok(())
            }
            _ => Err(format!(
                "应用资源包与系统资源冲突：{path}，请使用只含该应用独占资源的包"
            )),
        }
    }
    fn merge(target: &mut FsNode, source: FsNode) {
        if let (FsNode::Directory { children: a, .. }, FsNode::Directory { children: b, .. }) =
            (target, source)
        {
            for (name, node) in b {
                if let Some(existing) = a.get_mut(&name) {
                    merge(existing, node);
                } else {
                    a.insert(name, node);
                }
            }
        }
    }
    let FsNode::Directory { mut children, .. } = tree(source, 0)? else {
        return Err("invalid application resource root".into());
    };
    children.retain(|name, _| matches!(name.as_str(), "Library" | "System"));
    let source = FsNode::Directory {
        children,
        writeable: None,
    };
    check(root, &source, "")?;
    merge(root, source);
    Ok(())
}

pub(super) fn mount_imported_music(root: &mut FsNode, source: &Path) -> Result<(), String> {
    let source = source.join("Tracks");
    let node = if source.exists() { tree(&source, 0)? } else {
        FsNode::Directory { children: Default::default(), writeable: None }
    };
    let mut target = root;
    for component in ["var", "mobile", "Media"] {
        let FsNode::Directory { children, .. } = target else { return Err("media path is not a directory".into()) };
        target = children.entry(component.to_owned()).or_insert_with(|| FsNode::Directory {
            children: Default::default(), writeable: None
        });
    }
    let FsNode::Directory { children, .. } = target else { return Err("media path is not a directory".into()) };
    if children.contains_key("Imported") { return Err("imported media path already exists".into()); }
    children.insert("Imported".into(), node);
    Ok(())
}

fn tree(source: &Path, depth: usize) -> Result<FsNode, String> {
    if depth > 64 {
        return Err("resource tree too deep".into());
    }
    let kind = fs::symlink_metadata(source)
        .map_err(|e| e.to_string())?
        .file_type();
    if kind.is_file() {
        return Ok(FsNode::File {
            location: FileLocation::Path(source.to_owned()),
            writeable: false,
        });
    }
    if !kind.is_dir() {
        return Err("resource tree contains a symbolic link or special file".into());
    }
    let mut children = std::collections::HashMap::new();
    for entry in fs::read_dir(source).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let name = entry
            .file_name()
            .into_string()
            .map_err(|_| "non-UTF8 resource name")?;
        children.insert(name, tree(&entry.path(), depth + 1)?);
    }
    Ok(FsNode::Directory {
        children,
        writeable: None,
    })
}

/// Add read-only paths without replacing a sandbox, existing runtime file or library.
pub(super) fn mount(root: &mut FsNode, source: &Path) -> Result<(), String> {
    let FsNode::Directory { mut children, .. } = tree(source, 0)? else {
        return Err("resource root is not a directory".into());
    };
    let FsNode::Directory {
        children: target, ..
    } = root
    else {
        unreachable!()
    };
    if ["Library", "System"]
        .iter()
        .any(|name| children.contains_key(*name) && target.contains_key(*name))
    {
        return Err("resource mount conflicts with an existing runtime directory".into());
    }
    for name in ["Library", "System"] {
        if let Some(node) = children.remove(name) {
            if target.contains_key(name) {
                return Err(format!("resource mount conflicts with /{name}"));
            }
            target.insert(name.to_owned(), node);
        }
    }
    Ok(())
}

/// Optional app resources are keyed by their real bundle ID. Existing IPA
/// content wins, and the original Info.plist/executable are never replaced.
pub(super) fn mount_application(
    root: &mut FsNode,
    source: &Path,
    bundle_id: &str,
    bundle_path: &str,
) -> Result<(), String> {
    if bundle_id.is_empty()
        || matches!(bundle_id, "." | "..")
        || !bundle_id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'-' | b'_'))
    {
        return Err("invalid application resource identifier".into());
    }
    let source = source
        .join("Library/OldNewiOS/ApplicationResources")
        .join(bundle_id);
    if !source.exists() {
        return Ok(());
    }
    let info = plist::Value::from_file(source.join("Info.plist"))
        .map_err(|_| "application resources have no valid Info.plist")?;
    let info = info
        .as_dictionary()
        .ok_or("application resource Info.plist is not a dictionary")?;
    if info
        .get("CFBundleIdentifier")
        .and_then(plist::Value::as_string)
        != Some(bundle_id)
    {
        return Err("application resource identifier does not match guest".into());
    }
    let executable = info
        .get("CFBundleExecutable")
        .and_then(plist::Value::as_string);
    let FsNode::Directory { mut children, .. } = tree(&source, 0)? else {
        return Err("application resources are not a directory".into());
    };
    children.remove("Info.plist");
    children.remove("_CodeSignature");
    children.remove("embedded.mobileprovision");
    if let Some(executable) = executable {
        children.remove(executable);
    }
    let mut target = root;
    for component in bundle_path.split('/').filter(|part| !part.is_empty()) {
        let FsNode::Directory { children, .. } = target else {
            return Err("invalid app resource mount target".into());
        };
        target = children
            .get_mut(component)
            .ok_or("app resource mount target is missing")?;
    }
    fn merge(target: &mut FsNode, source: FsNode) {
        if let (
            FsNode::Directory {
                children: target, ..
            },
            FsNode::Directory {
                children: source, ..
            },
        ) = (target, source)
        {
            for (name, node) in source {
                if let Some(existing) = target.get_mut(&name) {
                    merge(existing, node);
                } else {
                    target.insert(name, node);
                }
            }
        }
    }
    merge(
        target,
        FsNode::Directory {
            children,
            writeable: None,
        },
    );
    Ok(())
}
