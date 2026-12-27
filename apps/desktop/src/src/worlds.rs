//! Durable local worlds survive WebView storage eviction and model removal.
//! An immutable mesh is written once. Commit its world only after every mesh exists.
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::Write,
    path::Path,
};
fn id(raw: &[u8]) -> String {
    hex::encode(Sha256::digest(raw))
}
fn valid(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}
fn error(e: std::io::Error) -> String {
    format!("World storage: {e}")
}
fn write(path: &Path, data: &[u8]) -> Result<(), String> {
    let temp = path.with_extension("partial");
    // A prior interrupted write may have left a partial file. Never truncate
    // through an existing link. The caller holds the shared store lock.
    if temp.try_exists().map_err(error)? {
        fs::remove_file(&temp).map_err(error)?;
    }
    let mut out = File::create_new(&temp).map_err(error)?;
    out.write_all(data).map_err(error)?;
    out.sync_all().map_err(error)?;
    drop(out);
    fs::rename(temp, path).map_err(error)
}
fn read(path: &Path, limit: u64) -> Result<Vec<u8>, String> {
    let meta = fs::symlink_metadata(path).map_err(error)?;
    if !meta.is_file() || meta.len() > limit {
        return Err("Invalid saved file".into());
    }
    fs::read(path).map_err(error)
}
fn object(path: &Path, key: &str) -> Result<Vec<u8>, String> {
    let data = read(path, 3200000)?;
    if id(&data) != key {
        return Err("Corrupt world mesh".into());
    }
    Ok(data)
}
fn intact(path: &Path, key: &str, size: u64) -> bool {
    // Avoid re-reading every mesh on every autosave. Revalidate new or
    // changed objects, and always check the actual bytes when opening one.
    use std::{collections::BTreeMap, path::PathBuf, sync::Mutex, time::SystemTime};
    static CHECKED: Mutex<BTreeMap<PathBuf, (SystemTime, u64)>> = Mutex::new(BTreeMap::new());
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    if !meta.is_file() || meta.len() != size {
        return false;
    }
    let Ok(stamp) = meta.modified() else {
        return object(path, key).is_ok();
    };
    let Ok(mut checked) = CHECKED.lock() else {
        return object(path, key).is_ok();
    };
    if checked.get(path) == Some(&(stamp, size)) {
        return true;
    }
    if object(path, key).is_err() {
        checked.remove(path);
        return false;
    }
    if checked.len() >= 16384 {
        checked.clear();
    }
    checked.insert(path.to_owned(), (stamp, size));
    true
}
fn manifest(path: &Path, key: &str) -> Result<String, String> {
    let bytes = read(path, 4194304 + 64)?;
    if bytes.len() < 65 || bytes[..64] != *id(&bytes[64..]).as_bytes() {
        return Err("Invalid world".into());
    }
    let text = std::str::from_utf8(&bytes[64..]).map_err(|_| "Invalid encoding")?;
    let data: Value = serde_json::from_str(text).map_err(|_| "Invalid world")?;
    if id(data["map"].as_str().ok_or("Missing map")?.as_bytes()) != key {
        return Err("Wrong world".into());
    }
    Ok(text.into())
}
fn store(base: &Path, action: &str, key: &str, payload: &str) -> Result<Vec<String>, String> {
    if action != "list" && !valid(key) {
        return Err("Invalid world key".into());
    }
    let shapes = base.join("shapes");
    super::models::safe(base, &shapes)?;
    super::models::safe(base, &base.join("access"))?;
    fs::create_dir_all(&shapes).map_err(error)?;
    let lock = File::options()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(base.join("access"))
        .map_err(error)?;
    lock.lock().map_err(error)?;
    let world = base.join(format!("{key}.scene"));
    let file = shapes.join(key);
    match action {
        "list" => {
            let mut entries = vec![];
            for file in fs::read_dir(base).map_err(error)?.flatten() {
                let path = file.path();
                if path.extension().is_none_or(|v| v != "scene") {
                    continue;
                }
                let Some(name) = path
                    .file_stem()
                    .and_then(|v| v.to_str())
                    .filter(|k| valid(k))
                else {
                    continue;
                };
                if let Ok(data) = manifest(&path, name) {
                    let value: Value = serde_json::from_str(&data).map_err(|_| "Invalid world")?;
                    entries.push(value["map"].as_str().unwrap_or_default().to_owned());
                }
            }
            Ok(entries)
        }
        "open" => Ok(vec![manifest(&world, key)?]),
        "read" => Ok(vec![STANDARD.encode(object(&file, key)?)]),
        "put" => {
            if payload.len() > 4300000 {
                return Err("Large mesh".into());
            }
            let data = STANDARD.decode(payload).map_err(|_| "Invalid mesh")?;
            if data.len() > 3200000 || id(&data) != key {
                return Err("Wrong mesh".into());
            }
            if object(&file, key).is_err() {
                write(&file, &data)?;
            }
            Ok(vec![])
        }
        "save" => {
            if payload.len() > 4194304 {
                return Err("Large world".into());
            }
            let desc: Value = serde_json::from_str(payload).map_err(|_| "Invalid world")?;
            let map = desc["map"].as_str().ok_or("Invalid map")?;
            if map.len() > 58000 || !map.starts_with("dream.") || id(map.as_bytes()) != key {
                return Err("Wrong world".into());
            }
            let mut missing = vec![];
            let mut unique = std::collections::HashSet::new();
            let assets = desc["shapes"].as_array().ok_or("Invalid world assets")?;
            if assets.len() > 8192 {
                return Err("Large world".into());
            }
            for entry in assets {
                let name = entry[0]
                    .as_str()
                    .filter(|v| valid(v))
                    .ok_or("Invalid mesh ID")?;
                let len = entry[1]
                    .as_u64()
                    .filter(|v| *v > 0 && *v <= 3200000)
                    .ok_or("Invalid size")?;
                if !unique.insert(name) {
                    return Err("Repeated mesh".into());
                }
                if !intact(&shapes.join(name), name, len) {
                    missing.push(name.into());
                }
            }
            if missing.is_empty() {
                // A second edition must not discard previously fixed district geometry.
                if world.exists() {
                    let prior: Value = serde_json::from_str(&manifest(&world, key)?)
                        .map_err(|_| "Invalid prior world")?;
                    let key_for = |s: &Value| (s[0].as_i64(), s[1].as_i64());
                    let next = desc["sites"]
                        .as_array()
                        .ok_or("Missing sites")?
                        .iter()
                        .map(|s| (key_for(s), s))
                        .collect::<std::collections::BTreeMap<_, _>>();
                    for old in prior["sites"].as_array().ok_or("Invalid saved sites")? {
                        let current = next
                            .get(&key_for(old))
                            .ok_or("Existing world has additional sites")?;
                        if (old[2] == true && (current[2] != true || old[3] != current[3]))
                            || old[3].as_array().is_some_and(|ids| {
                                ids.iter()
                                    .enumerate()
                                    .any(|(i, v)| !v.is_null() && v != &current[3][i])
                            })
                        {
                            return Err("Conflicting saved geometry".into());
                        }
                    }
                }
                write(
                    &world,
                    format!("{}{payload}", id(payload.as_bytes())).as_bytes(),
                )?;
            }
            Ok(missing)
        }
        _ => Err("Unknown world action".into()),
    }
}
#[tauri::command]
pub(crate) async fn world_store(
    action: String,
    key: String,
    payload: String,
) -> Result<Vec<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let base = std::path::PathBuf::from(
            std::env::var_os("LOCALAPPDATA").ok_or("Missing local storage")?,
        )
        .join("DroneDream")
        .join("Worlds");
        store(&base, &action, &key, &payload)
    })
    .await
    .map_err(|_| "World worker unavailable")?
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn commits_only_complete_snapshots() {
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let key = id(b"dream.test");
        let asset = id(b"mesh");
        let data=serde_json::json!({"map":"dream.test","sites":[[0,0,true,[asset]]],"shapes":[[asset,4,0]]}).to_string();
        assert_eq!(
            store(&root, "save", &key, &data).unwrap(),
            vec![asset.clone()]
        );
        assert!(store(&root, "list", "", "").unwrap().is_empty());
        assert!(store(&root, "put", &asset, "invalid").is_err());
        store(&root, "put", &asset, &STANDARD.encode(b"mesh")).unwrap();
        store(&root, "save", &key, &data).unwrap();
        let path = root.join("shapes").join(&asset);
        fs::write(&path, b"bad!").unwrap();
        File::options()
            .write(true)
            .open(path)
            .unwrap()
            .set_modified(std::time::UNIX_EPOCH)
            .unwrap();
        assert_eq!(
            store(&root, "save", &key, &data).unwrap(),
            vec![asset.clone()]
        );
        store(&root, "put", &asset, &STANDARD.encode(b"mesh")).unwrap();
        assert!(store(&root, "save", &key, &data).unwrap().is_empty());
        assert!(store(
            &root,
            "save",
            &key,
            r#"{"map":"dream.test","shapes":[],"sites":[]}"#
        )
        .is_err());
        assert_eq!(store(&root, "open", &key, "").unwrap(), vec![data]);
        assert!(store(&root, "read", "../../", "").is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
