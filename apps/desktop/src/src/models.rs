//! One offline store for all editions. Only the compiled catalogue can name
//! files, origins, sizes and digests. Downloads never receive mission data.
use reqwest::blocking::Client;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, LazyLock, Mutex,
    },
    time::{Duration, Instant},
};
use tauri_plugin_dialog::DialogExt;

type Result<T> = std::result::Result<T, String>;
#[derive(Deserialize)]
struct Pack {
    name: String,
    url: String,
    files: Vec<(String, u64, String)>,
}
static PACKS: LazyLock<BTreeMap<String, Pack>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("models.json")).expect("compiled model catalogue")
});
static TRANSFERS: Mutex<BTreeMap<String, Arc<AtomicBool>>> = Mutex::new(BTreeMap::new());
#[derive(Serialize, Debug)]
pub(crate) struct Status {
    id: String,
    name: String,
    total: u64,
    received: u64,
    installed: bool,
    busy: bool,
    update: bool,
    digest: String,
}
fn disk(e: std::io::Error) -> String {
    format!("Model storage: {e}")
}
fn root() -> Result<PathBuf> {
    let path = PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("Missing application data")?)
        .join("DroneDream")
        .join("Models");
    if !path.is_absolute() {
        return Err("Invalid model storage".into());
    }
    Ok(path)
}
fn pack(id: &str) -> Result<&'static Pack> {
    PACKS.get(id).ok_or_else(|| "Unknown model".into())
}
fn location(root: &Path, id: &str) -> Result<PathBuf> {
    pack(id)?;
    let dir = root.join(id);
    fs::create_dir_all(&dir).map_err(disk)?;
    safe(root, &dir)?;
    Ok(dir)
}
// Never write through a junction or symbolic link inside the managed store.
pub(super) fn safe(root: &Path, path: &Path) -> Result<()> {
    let mut current = Some(path);
    while let Some(p) = current {
        if !p.starts_with(root) {
            return Err("Invalid model path".into());
        }
        match fs::symlink_metadata(p) {
            Ok(meta) => {
                #[cfg(windows)]
                {
                    use std::os::windows::fs::MetadataExt;
                    if meta.file_attributes() & 0x400 != 0 {
                        return Err("Unexpected model link".into());
                    }
                }
                if meta.is_symlink() {
                    return Err("Unexpected model link".into());
                }
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
            Err(e) => return Err(disk(e)),
        }
        if p == root {
            return Ok(());
        }
        current = p.parent();
    }
    Err("Invalid model root".into())
}
fn exclusive(dir: &Path) -> Result<File> {
    let path = dir.join("access");
    safe(dir, &path)?;
    let f = File::options()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(path)
        .map_err(disk)?;
    f.try_lock()
        .map_err(|_| "Model in use by another window or edition".to_string())?;
    Ok(f)
}
fn identity(p: &Pack) -> String {
    hex::encode(Sha256::digest(
        serde_json::to_vec(&p.files).expect("static file metadata"),
    ))
}
fn check(file: &Path, size: u64, digest: &str) -> Result<()> {
    let mut src = File::open(file).map_err(disk)?;
    if src.metadata().map_err(disk)?.len() != size {
        return Err("Incomplete model".into());
    }
    let mut hash = Sha256::new();
    std::io::copy(&mut src, &mut hash).map_err(disk)?;
    if hex::encode(hash.finalize()) != digest {
        return Err("Model checksum mismatch".into());
    }
    Ok(())
}
fn verified(dir: &Path, p: &Pack) -> Result<()> {
    for (file, size, digest) in &p.files {
        let path = dir.join(file);
        safe(dir, &path)?;
        check(&path, *size, digest)?;
    }
    Ok(())
}
fn status(root: &Path, id: &str) -> Result<Status> {
    let p = pack(id)?;
    let dir = root.join(id);
    let live = dir.join("current");
    let pending = dir.join("pending");
    let digest = identity(p);
    safe(root, &live.join("identity"))?;
    let update =
        live.exists() && fs::read_to_string(live.join("identity")).unwrap_or_default() != digest;
    let mut installed = live.exists() && !update;
    let (mut total, mut received) = (0, 0);
    for (file, size, _) in &p.files {
        let here = live.join(file);
        let part = pending.join(file);
        safe(root, &here)?;
        safe(root, &part)?;
        total += size;
        received += File::open(&part)
            .and_then(|file| file.metadata())
            .map(|m| m.len().min(*size))
            .unwrap_or_default();
        installed &= here
            .metadata()
            .is_ok_and(|m| m.is_file() && m.len() == *size);
    }
    let busy = TRANSFERS
        .lock()
        .map_err(|_| "Unavailable")?
        .contains_key(id);
    Ok(Status {
        id: id.into(),
        name: p.name.clone(),
        total,
        received,
        installed,
        busy,
        update,
        digest,
    })
}
fn continuing(header: &str, start: u64, end: u64, total: u64) -> bool {
    header == format!("bytes {start}-{end}/{total}")
}
fn receive(client: &Client, url: &str, path: &Path, total: u64, stop: &AtomicBool) -> Result<()> {
    let mut pos = path.metadata().map(|x| x.len()).unwrap_or(0);
    if pos > total {
        fs::remove_file(path).map_err(disk)?;
        pos = 0;
    }
    let mut buf = vec![0; 128 * 1024];
    while pos < total {
        if stop.load(Ordering::Relaxed) {
            return Err("paused".into());
        }
        let end = (pos + 16 * 1024 * 1024 - 1).min(total - 1);
        let mut res = client
            .get(url)
            .header("Accept-Encoding", "identity")
            .header("Range", format!("bytes={pos}-{end}"))
            .send()
            .map_err(|_| "Download interrupted")?;
        let limit = match res.status().as_u16() {
            206 if res
                .headers()
                .get("content-range")
                .and_then(|v| v.to_str().ok())
                .is_some_and(|h| continuing(h, pos, end, total)) =>
            {
                end + 1
            }
            200 if pos == 0 => total,
            _ => {
                return Err(format!(
                    "Unexpected model response ({})",
                    res.status().as_u16()
                ))
            }
        };
        if res.content_length().is_some_and(|n| n != limit - pos) {
            return Err("Incorrect download size".into());
        }
        let mut out = File::options()
            .create(true)
            .append(true)
            .open(path)
            .map_err(disk)?;
        loop {
            if stop.load(Ordering::Relaxed) {
                return Err("paused".into());
            }
            let n = res.read(&mut buf).map_err(|_| "Download interrupted")?;
            if n == 0 {
                break;
            }
            if pos + n as u64 > limit {
                return Err("Incorrect download size".into());
            }
            out.write_all(&buf[..n]).map_err(disk)?;
            pos += n as u64;
        }
        if pos != limit {
            return Err("Download interrupted".into());
        }
        out.sync_data().map_err(disk)?;
    }
    Ok(())
}
fn clear(dir: &Path, section: &str) -> Result<()> {
    let target = dir.join(section);
    safe(dir, &target)?;
    if target.exists() {
        if target.canonicalize().map_err(disk)?.parent() != Some(&dir.canonicalize().map_err(disk)?)
        {
            return Err("Unexpected store location".into());
        }
        fs::remove_dir_all(target).map_err(disk)?;
    }
    Ok(())
}
fn activate(dir: &Path) -> Result<()> {
    let live = dir.join("current");
    let prior = dir.join("previous");
    let pending = dir.join("pending");
    for p in [&live, &pending, &prior] {
        safe(dir, p)?;
    }
    if live.exists() {
        clear(dir, "previous")?;
        fs::rename(&live, &prior).map_err(disk)?;
    }
    if let Err(e) = fs::rename(pending, &live) {
        if prior.exists() {
            fs::rename(prior, live).map_err(disk)?;
        }
        return Err(disk(e));
    }
    Ok(())
}
fn install(dir: &Path, p: &Pack, source: Option<&Path>, stop: &AtomicBool) -> Result<()> {
    let pending = dir.join("pending");
    let marker = pending.join("identity");
    safe(dir, &marker)?;
    let digest = identity(p);
    if pending.exists() && fs::read_to_string(&marker).unwrap_or_default() != digest {
        clear(dir, "pending")?;
    }
    fs::create_dir_all(&pending).map_err(disk)?;
    fs::write(marker, digest).map_err(disk)?;
    let client = Client::builder()
        .user_agent("DroneDream")
        .https_only(true)
        .connect_timeout(Duration::from_secs(12))
        .timeout(Duration::from_secs(180))
        .build()
        .map_err(|_| "Download client unavailable")?;
    for (name, size, hash) in &p.files {
        if stop.load(Ordering::Relaxed) {
            return Err("paused".into());
        }
        let path = pending.join(name);
        safe(dir, &path)?;
        fs::create_dir_all(path.parent().unwrap()).map_err(disk)?;
        if let Some(folder) = source {
            let input = folder.join(name);
            safe(folder, &input)?;
            if !input.is_file()
                || input.metadata().map_err(disk)?.len() != *size
                || input
                    .canonicalize()
                    .map_err(disk)?
                    .starts_with(dir.canonicalize().map_err(disk)?)
            {
                return Err("Choose the original model folder".into());
            }
            fs::copy(input, &path).map_err(disk)?;
        } else {
            receive(&client, &format!("{}{name}", p.url), &path, *size, stop)?;
        }
        if let Err(e) = check(&path, *size, hash) {
            fs::remove_file(path).map_err(disk)?;
            return Err(e);
        }
    }
    if stop.load(Ordering::Relaxed) {
        return Err("paused".into());
    }
    activate(dir)?;
    // Recovery copy is only needed for a different revision.
    if fs::read_to_string(dir.join("previous/identity")).ok() == Some(identity(p)) {
        clear(dir, "previous")?;
    }
    Ok(())
}
fn manage(root: &Path, id: &str, action: &str, source: Option<&Path>) -> Result<()> {
    let p = pack(id)?;
    let dir = location(root, id)?;
    if action == "pause" {
        if let Some(s) = TRANSFERS.lock().map_err(|_| "Unavailable")?.get(id) {
            s.store(true, Ordering::Relaxed);
        }
        return Ok(());
    }
    #[cfg(windows)]
    if matches!(id, "shapes" | "translator" | "clip") {
        let mut active = GENERATOR.lock().map_err(|_| "Generator busy")?;
        if let Some((child, _)) = active.as_mut() {
            if !child.is_running()? {
                *active = None;
            }
        }
    }
    let _guard = exclusive(&dir)?;
    if !dir.join("current").exists() && dir.join("previous").exists() {
        safe(&dir, &dir.join("previous"))?;
        fs::rename(dir.join("previous"), dir.join("current")).map_err(disk)?;
    }
    match action {
        "remove" => {
            for slot in ["pending", "current", "previous"] {
                clear(&dir, slot)?;
            }
            Ok(())
        }
        "cancel" => clear(&dir, "pending"),
        "verify" => verified(&dir.join("current"), p),
        "download" | "import" => {
            if action == "import" && source.is_none() {
                return Err("No model folder selected".into());
            }
            let stop = Arc::new(AtomicBool::new(false));
            TRANSFERS
                .lock()
                .map_err(|_| "Unavailable")?
                .insert(id.into(), stop.clone());
            let result = install(&dir, p, source, &stop);
            TRANSFERS.lock().map_err(|_| "Unavailable")?.remove(id);
            result
        }
        _ => Err("Unsupported model action".into()),
    }
}
#[tauri::command]
pub(crate) async fn model_library(
    app: tauri::AppHandle,
    id: String,
    action: String,
) -> Result<Vec<Status>> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = root()?;
        if action != "list" {
            pack(&id)?;
            let source = if action == "import" {
                Some(
                    app.dialog()
                        .file()
                        .blocking_pick_folder()
                        .ok_or("paused")?
                        .into_path()
                        .map_err(|_| "Invalid folder")?,
                )
            } else {
                None
            };
            manage(&root, &id, &action, source.as_deref())?;
        }
        PACKS.keys().map(|k| status(&root, k)).collect()
    })
    .await
    .map_err(|_| "Model worker unavailable")?
}

#[cfg(windows)]
fn restricted(program: &Path) -> Result<std::process::Command> {
    let mut cmd = crate::process::windows_command(program.to_str().ok_or("Invalid helper path")?);
    cmd.env_clear();
    for key in [
        "SYSTEMROOT",
        "WINDIR",
        "PATH",
        "TEMP",
        "TMP",
        "LOCALAPPDATA",
        "APPDATA",
        "HOME",
        "USERPROFILE",
        "PROGRAMFILES",
        "PROGRAMDATA",
        "CUDA_PATH",
    ] {
        if let Some(v) = std::env::var_os(key) {
            cmd.env(key, v);
        }
    }
    Ok(cmd)
}
fn ready(root: &Path, id: &str) -> Result<(File, PathBuf)> {
    let dir = location(root, id)?;
    let guard = exclusive(&dir)?;
    if !status(root, id)?.installed {
        return Err(format!("Install {id} first"));
    }
    let path = dir.join("current");
    verified(&path, pack(id)?)?;
    Ok((guard, path))
}

#[cfg(windows)]
fn engine(path: &Path) -> Result<PathBuf> {
    // Unpack only the verified CPU server and its adjacent libraries. Recheck
    // extracted files before use, even if another edition extracted them.
    let archive = path.join(&pack("engine")?.files[0].0);
    let mut zip =
        zip::ZipArchive::new(File::open(archive).map_err(disk)?).map_err(|_| "Invalid engine")?;
    let bin = path.join("bin");
    safe(path, &bin)?;
    fs::create_dir_all(&bin).map_err(disk)?;
    let mut names = std::collections::BTreeSet::new();
    for i in 0..zip.len() {
        let mut z = zip.by_index(i).map_err(|_| "Invalid archive")?;
        let entry = z.enclosed_name().ok_or("Invalid path")?;
        let Some(name) = entry.file_name().and_then(|x| x.to_str()) else {
            continue;
        };
        if name != "llama-server.exe" && !name.ends_with(".dll") {
            continue;
        }
        if !names.insert(name.to_owned()) || z.size() > 200 * 1024 * 1024 {
            return Err("Invalid engine entry".into());
        }
        let dst = bin.join(name);
        safe(path, &dst)?;
        let mut content = Vec::new();
        z.read_to_end(&mut content).map_err(disk)?;
        if fs::read(&dst).ok().as_ref() != Some(&content) {
            fs::write(&dst, &content).map_err(disk)?;
        }
    }
    if !names.contains("llama-server.exe")
        || fs::read_dir(&bin).map_err(disk)?.any(|e| {
            e.is_err() || !names.contains(e.unwrap().file_name().to_string_lossy().as_ref())
        })
    {
        return Err("Unexpected engine files".into());
    }
    Ok(bin.join("llama-server.exe"))
}

#[cfg(windows)]
fn draft(
    root: &Path,
    id: &str,
    digest: &str,
    prompt: &str,
    world: bool,
    image: Option<String>,
) -> Result<String> {
    use serde_json::{json, Value};
    if !matches!(id, "language" | "vision")
        || identity(pack(id)?) != digest
        || prompt.is_empty()
        || prompt.len() > 12288
    {
        return Err("Invalid local draft".into());
    }
    let mut content = vec![json!({"type":"text","text":prompt})];
    if let Some(data) = image {
        use base64::Engine;
        let raw = data
            .strip_prefix("data:image/jpeg;base64,")
            .ok_or("Invalid image")?;
        if id != "vision"
            || raw.len() > 900000
            || !base64::engine::general_purpose::STANDARD
                .decode(raw)
                .is_ok_and(|v| v.starts_with(&[255, 216, 255]))
        {
            return Err("Invalid local picture".into());
        }
        content.push(json!({"type":"image_url","image_url":{"url":data}}));
    }
    let (_weights, path) = ready(root, id)?;
    let (_runtime, folder) = ready(root, "engine")?;
    let program = engine(&folder)?;
    let listener = std::net::TcpListener::bind(("127.0.0.1", 0)).map_err(disk)?;
    let port = listener.local_addr().map_err(disk)?.port();
    let key = uuid::Uuid::new_v4().to_string();
    let mut cmd = restricted(&program)?;
    cmd.current_dir(program.parent().unwrap())
        .arg("-m")
        .arg(path.join(&pack(id)?.files[0].0))
        .args([
            "--host",
            "127.0.0.1",
            "--port",
            &port.to_string(),
            "--api-key",
            &key,
            "--no-webui",
            "--ctx-size",
            "8192",
            "--parallel",
            "1",
            "--threads",
            "4",
            "--reasoning",
            "off",
            "--jinja",
        ]);
    if content.len() > 1 {
        cmd.arg("--mmproj").arg(path.join(&pack(id)?.files[1].0));
    }
    let client = Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(1))
        .build()
        .map_err(|_| "No local client")?;
    drop(listener);
    let mut child = crate::process::spawn_contained_background(cmd, "Local drafts")?;
    let base = format!("http://127.0.0.1:{port}");
    let start = Instant::now();
    loop {
        if !child.is_running()? || start.elapsed() > Duration::from_secs(90) {
            return Err("Local model failed to start".into());
        }
        if client
            .get(format!("{base}/health"))
            .timeout(Duration::from_secs(1))
            .send()
            .is_ok_and(|r| r.status().is_success())
        {
            break;
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    if !child.is_running()? {
        return Err("Local model stopped".into());
    }
    let data = json!({"messages":[{"role":"user","content":content}],"temperature":0.2,"max_tokens":if world{1800}else{320},"response_format":{"type":"json_object"},"chat_template_kwargs":{"enable_thinking":false}});
    let res = client
        .post(format!("{base}/v1/chat/completions"))
        .bearer_auth(key)
        .timeout(Duration::from_secs(180))
        .json(&data)
        .send()
        .and_then(|r| r.error_for_status())
        .map_err(|_| "Local inference failed")?;
    let body: Value =
        serde_json::from_reader(res.take(65536)).map_err(|_| "Invalid local response")?;
    let answer = &body["choices"][0];
    if answer["finish_reason"] != "stop" {
        return Err("Incomplete draft".into());
    }
    answer["message"]["content"]
        .as_str()
        .filter(|s| {
            s.len() <= 16384 && serde_json::from_str::<Value>(s).is_ok_and(|v| v.is_object())
        })
        .map(str::to_owned)
        .ok_or_else(|| "Invalid draft".into())
}
#[tauri::command]
pub(crate) async fn model_draft(
    id: String,
    digest: String,
    prompt: String,
    world: bool,
    image: Option<String>,
) -> Result<String> {
    #[cfg(windows)]
    return tauri::async_runtime::spawn_blocking(move || {
        draft(&root()?, &id, &digest, &prompt, world, image)
    })
    .await
    .map_err(|_| "Local model unavailable")?;
    #[cfg(not(windows))]
    Err("Windows required".into())
}

// Keep isolated Python imports. A neighbouring user-supplied surface.py
// must never run when a local set of tensor weights is selected.
#[cfg(any(windows, test))]
fn sculptor() -> Result<Vec<u8>> {
    let mut archive = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
    for (name, source) in [
        (
            "__main__.py",
            include_str!("../../../../tools/maps/neural.py"),
        ),
        (
            "surface.py",
            include_str!("../../../../tools/maps/surface.py"),
        ),
    ] {
        let options = zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Stored);
        archive
            .start_file(name, options)
            .map_err(|e| e.to_string())?;
        archive.write_all(source.as_bytes()).map_err(disk)?;
    }
    Ok(archive.finish().map_err(|e| e.to_string())?.into_inner())
}

#[cfg(windows)]
static GENERATOR: Mutex<Option<(crate::process::ContainedChild, Vec<File>)>> = Mutex::new(None);
#[cfg(windows)]
fn sculpt(start: bool, cpu: bool) -> Result<()> {
    let mut active = GENERATOR.lock().map_err(|_| "Generator busy")?;
    if !start {
        *active = None;
        return Ok(());
    }
    if let Some((child, _)) = active.as_mut() {
        if child.is_running()? {
            return Ok(());
        }
    }
    *active = None;
    let root = root()?;
    let (lease, path) = ready(&root, "shapes")?;
    let mut leases = vec![lease];
    let script = root.join("neural.pyz");
    safe(&root, &script)?;
    fs::write(&script, sculptor()?).map_err(disk)?;
    let python = std::env::var_os("DRONEDREAM_SCULPTOR")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute() && p.is_file())
        .ok_or("python")?;
    let mut cmd = restricted(&python)?;
    cmd.current_dir(&root)
        .args(["-I", "-B", "-u"])
        .arg(script)
        .arg(path)
        .args(["--idle", "300"])
        .env("HF_HUB_OFFLINE", "1")
        .env("TRANSFORMERS_OFFLINE", "1");
    let filter = |key: &str| -> Result<Option<PathBuf>> {
        let Some(path) = std::env::var_os(key).map(PathBuf::from) else {
            return Ok(None);
        };
        if !path.is_absolute()
            || path.extension().and_then(|s| s.to_str()) != Some("safetensors")
            || !path.is_file()
            || path.metadata().map_err(disk)?.len() > 1024 * 1024
        {
            return Err(format!("Invalid local model path for {key}"));
        }
        Ok(Some(path))
    };
    let detail = filter("DRONEDREAM_SURFACE_DETAIL")?;
    if let Some(path) = filter("DRONEDREAM_SURFACE")? {
        cmd.arg("--surface").arg(path);
        if let Some(detail) = detail {
            cmd.arg("--detail").arg(detail);
        }
    } else if detail.is_some() {
        return Err("Missing base surface weights".into());
    } else {
        cmd.arg("--no-surface");
    }
    if cpu {
        cmd.arg("--cpu");
    }
    for (id, option) in [("translator", "--translator"), ("clip", "--vision")] {
        if id == "clip" && cpu {
            continue;
        }
        if status(&root, id)?.installed {
            let (guard, folder) = ready(&root, id)?;
            leases.push(guard);
            cmd.arg(option).arg(folder);
        } else if id == "translator" {
            cmd.arg("--no-translator");
        }
    }
    let mut child = crate::process::spawn_contained_background(cmd, "Neural surfaces")?;
    let start = Instant::now();
    let client = Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(1))
        .build()
        .map_err(|_| "No local client")?;
    while start.elapsed() < Duration::from_secs(180) && child.is_running()? {
        if client
            .get("http://127.0.0.1:17487/ready")
            .send()
            .is_ok_and(|r| r.status().is_success())
        {
            *active = Some((child, leases));
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    Err("generator".into())
}
#[tauri::command]
pub(crate) async fn model_sculpt(start: bool, cpu: bool) -> Result<()> {
    #[cfg(windows)]
    return tauri::async_runtime::spawn_blocking(move || sculpt(start, cpu))
        .await
        .map_err(|_| "Local generator unavailable")?;
    #[cfg(not(windows))]
    Err("Windows required".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn isolated_generator_has_its_filter_without_private_weights() {
        let bytes = sculptor().unwrap();
        let mut zip = zip::ZipArchive::new(std::io::Cursor::new(bytes)).unwrap();
        assert_eq!(zip.len(), 2);
        assert!(zip.by_name("__main__.py").is_ok());
        assert!(zip.by_name("surface.py").is_ok());
    }
    #[test]
    fn catalogue_is_bounded_and_resumable() {
        assert!(pack("../bad").is_err());
        assert!(continuing("bytes 8-9/10", 8, 9, 10));
        assert!(!continuing("bytes 0-9/10", 8, 9, 10));
        for p in PACKS.values() {
            assert!(p.url.starts_with("https://"));
            for (f, n, d) in &p.files {
                assert!(Path::new(f)
                    .components()
                    .all(|c| matches!(c, std::path::Component::Normal(_))));
                assert!(*n > 0 && hex::decode(d).unwrap().len() == 32);
            }
        }
    }
    #[test]
    fn bad_import_does_not_displace_live_weights() {
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let src = root.join("source");
        fs::create_dir_all(&src).unwrap();
        let dir = location(&root, "language").unwrap();
        let g = exclusive(&dir).unwrap();
        assert!(exclusive(&dir).is_err());
        let file = src.join("weights");
        let p = Pack {
            name: "test".into(),
            url: "".into(),
            files: vec![("weights".into(), 3, hex::encode(Sha256::digest(b"abc")))],
        };
        fs::write(&file, b"abc").unwrap();
        let stop = AtomicBool::new(false);
        install(&dir, &p, Some(&src), &stop).unwrap();
        fs::write(&file, b"def").unwrap();
        assert!(install(&dir, &p, Some(&src), &stop).is_err());
        verified(&dir.join("current"), &p).unwrap();
        stop.store(true, Ordering::Relaxed);
        assert_eq!(install(&dir, &p, Some(&src), &stop).unwrap_err(), "paused");
        drop(g);
        manage(&root, "language", "remove", None).unwrap();
        assert!(file.exists() && !dir.join("current").exists());
        fs::remove_dir_all(root).unwrap();
    }
    #[cfg(windows)]
    #[test]
    #[ignore = "opt-in download and offline inference with the published assets"]
    fn offline_draft() {
        let root = PathBuf::from(std::env::var_os("DRONEDREAM_TEST_MODELS").unwrap());
        for id in ["engine", "language"] {
            if !status(&root, id).unwrap().installed {
                manage(&root, id, "download", None).unwrap();
            }
            eprintln!("Ready {}", id);
        }
        let text = draft(
            &root,
            "language",
            &identity(pack("language").unwrap()),
            "Return a JSON object with field weather. Use snow for a snowy city.",
            false,
            None,
        )
        .unwrap();
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(&text).unwrap()["weather"],
            "snow"
        );
    }
}
