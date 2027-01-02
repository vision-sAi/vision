//! The window's link to `vision serve`. The server takes its key only in an `Authorization` header and
//! answers no cross-origin requests, so the web view can't reach it itself: the socket and every HTTP
//! call live here, and frames go up to the page as `frame` events.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tauri::menu::{Menu, MenuItem, MenuItemBuilder, PredefinedMenuItem, SubmenuBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, Runtime, State, WindowEvent};
use tauri_plugin_notification::NotificationExt;
use tokio::sync::mpsc;
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::tungstenite::protocol::frame::coding::CloseCode;
use tokio_tungstenite::tungstenite::Message;

mod mic;
mod dictation;
mod preview;
mod proven;

/// A Vision to talk to: the address the pairing code names and its key.
#[derive(Clone, Serialize, Deserialize)]
struct Pairing {
    url: String,
    token: String,
    #[serde(default)]
    name: String,
    /// Which install it is, in its own words (`machine` in its hello): the same whichever address it is reached at.
    #[serde(default)]
    machine: String,
}

struct Link {
    pairing: Mutex<Option<Pairing>>,
    outbox: Mutex<Option<mpsc::UnboundedSender<String>>>,
    /// Bumped on every (re)connect or unpair: a socket task from an older one stops.
    generation: AtomicU64,
    http: reqwest::Client,
}

impl Default for Link {
    /// The client notices a computer that has gone (asleep, off the network) while a long answer is waited for.
    fn default() -> Self {
        let http = reqwest::Client::builder()
            .connect_timeout(ANSWER_WAIT)
            .tcp_keepalive(Duration::from_secs(30))
            .use_preconfigured_tls((*proven::tls_config()).clone()) // a computer's own certificate, by its fingerprint
            .build()
            .unwrap_or_default();
        Self { pairing: Default::default(), outbox: Default::default(), generation: Default::default(), http }
    }
}

const ANSWER_WAIT: Duration = Duration::from_secs(60);
/// What Vision gives git for a merge (GIT_LONG_S in vision/runs.py), and a little for its answer.
const MERGE_WAIT: Duration = Duration::from_secs(31 * 60);

/// How long an answer may take. A merge has a big repository or its hooks to wait for, and mustn't look failed meanwhile.
fn answer_wait(method: &reqwest::Method, path: &str) -> Duration {
    if method == reqwest::Method::POST && path.ends_with("/merge") { MERGE_WAIT } else { ANSWER_WAIT }
}

/// Vision's no, as the page gets it: the status code, and its own words (`errorOf` in http.ts).
fn refused(code: u16, data: &Value) -> Value {
    let detail = data.get("detail").and_then(Value::as_str).filter(|d| !d.is_empty());
    json!({ "status": code, "detail": detail.map_or_else(|| format!("HTTP {code}"), str::to_string) })
}

fn normalize(address: &str) -> Option<String> {
    let mut s = address.trim().to_string();
    if s.is_empty() {
        return None;
    }
    if !s.contains("://") {
        s = format!("https://{s}");
    }
    while s.ends_with('/') {
        s.pop();
    }
    Some(s)
}

fn socket_url(base: &str) -> String {
    if let Some(rest) = base.strip_prefix("http://") {
        format!("ws://{rest}/ws")
    } else if let Some(rest) = base.strip_prefix("https://") {
        format!("wss://{rest}/ws")
    } else {
        format!("{base}/ws")
    }
}

/// The single pairing an older version kept, read in once into computers.json.
fn pairing_file(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|d| d.join("pairing.json"))
}

/// Every computer this window has been paired with, and the one it talks to now (by address). Kept in
/// computers.json; an older single pairing.json is read in as the first.
#[derive(Default, Serialize, Deserialize)]
struct Computers {
    #[serde(default)]
    current: String,
    #[serde(default)]
    list: Vec<Pairing>,
}

impl Computers {
    fn current(&self) -> Option<&Pairing> {
        self.list.iter().find(|p| p.url == self.current)
    }
    fn find_mut(&mut self, url: &str) -> Option<&mut Pairing> {
        self.list.iter_mut().find(|p| p.url == url)
    }
}

fn computers_file(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|d| d.join("computers.json"))
}

fn load_computers(app: &AppHandle) -> Computers {
    if let Some(saved) = computers_file(app).and_then(|f| std::fs::read_to_string(f).ok()).and_then(|t| serde_json::from_str(&t).ok()) {
        return saved;
    }
    let old: Option<Pairing> = pairing_file(app).and_then(|f| std::fs::read_to_string(f).ok()).and_then(|t| serde_json::from_str(&t).ok());
    match old {
        Some(p) => Computers { current: p.url.clone(), list: vec![p] },
        None => Computers::default(),
    }
}

fn save_computers(app: &AppHandle, all: &Computers) -> Result<(), String> {
    let path = computers_file(app).ok_or("no config folder")?;
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    std::fs::write(&path, serde_json::to_vec_pretty(all).unwrap()).map_err(|e| e.to_string())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600));
    }
    if let Some(old) = pairing_file(app) {
        let _ = std::fs::remove_file(old); // read in already
    }
    Ok(())
}

/// Keep which install answers at a saved address, once it has said so (`hello` is its greeting, or its `GET /health`).
/// On the main thread, where the commands that change the list run.
fn learn_machine(app: &AppHandle, url: &str, hello: &Value) {
    let Some(machine) = hello.get("machine").and_then(Value::as_str).filter(|m| !m.is_empty()) else { return };
    let (app, url, machine) = (app.clone(), url.to_string(), machine.to_string());
    let _ = app.clone().run_on_main_thread(move || {
        let mut all = load_computers(&app);
        if let Some(known) = all.find_mut(&url).filter(|p| p.machine != machine) {
            known.machine = machine;
            let _ = save_computers(&app, &all);
        }
    });
}

/// The computer this window talks to now.
fn load_pairing(app: &AppHandle) -> Option<Pairing> {
    load_computers(app).current().cloned()
}

/// Stop talking to anything (the socket closes; the list is left as it is).
fn hang_up(app: &AppHandle) {
    let link = app.state::<Link>();
    link.generation.fetch_add(1, Ordering::SeqCst);
    *link.outbox.lock().unwrap() = None;
    *link.pairing.lock().unwrap() = None;
}

/// How the connection stands. `url`: whose, as the page may have gone on to another computer by the time it hears.
fn status(app: &AppHandle, url: &str, state: &str, detail: &str) {
    let _ = app.emit("connection", json!({"computer_url": url, "state": state, "detail": detail}));
}

/// Keep a socket open to the paired Vision until the generation moves on: frames in go up as events,
/// frames from the page go out, a ping every 20 s, and a dropped connection is retried with backoff. Every frame says
/// whose it is (`computer_url`), and none goes up once the window talks to another computer.
async fn run_socket(app: AppHandle, pairing: Pairing, generation: u64, mut outbox: mpsc::UnboundedReceiver<String>) {
    let link = app.state::<Link>();
    let current = || link.generation.load(Ordering::SeqCst) == generation;
    let mut wait = 1u64;
    while current() {
        status(&app, &pairing.url, "connecting", "");
        // Another computer's http address gets the key only once what answers there has proved it is that computer,
        // and then over its own HTTPS port (proven.rs).
        let base = match proven::route(&pairing.url, &pairing.token).await {
            Ok(base) => base,
            Err(_) if !current() => return,
            Err(why) => {
                status(&app, &pairing.url, "offline", &why);
                tokio::time::sleep(Duration::from_secs(wait)).await;
                wait = (wait * 2).min(15);
                continue;
            }
        };
        let mut request = match socket_url(&base).into_client_request() {
            Ok(r) => r,
            Err(e) => {
                status(&app, &pairing.url, "error", &format!("bad address: {e}"));
                return;
            }
        };
        request.headers_mut().insert("Authorization", format!("Bearer {}", pairing.token).parse().unwrap());
        let secure = Some(tokio_tungstenite::Connector::Rustls(proven::tls_config()));
        let socket = tokio::time::timeout(Duration::from_secs(15), tokio_tungstenite::connect_async_tls_with_config(request, None, false, secure)).await;
        if !current() { return }
        let (mut sink, mut stream) = match socket {
            Ok(Ok((ws, _))) => ws.split(),
            Ok(Err(e)) => {
                status(&app, &pairing.url, "offline", &e.to_string());
                tokio::time::sleep(Duration::from_secs(wait)).await;
                wait = (wait * 2).min(15);
                continue;
            }
            Err(_) => {
                status(&app, &pairing.url, "offline", "timed out");
                tokio::time::sleep(Duration::from_secs(wait)).await;
                wait = (wait * 2).min(15);
                continue;
            }
        };
        let mut ping = tokio::time::interval(Duration::from_secs(20));
        let mut check = tokio::time::interval(Duration::from_millis(500));
        let mut refused = false;
        loop {
            tokio::select! {
                incoming = stream.next() => match incoming {
                    Some(Ok(Message::Text(text))) => {
                        if !current() { let _ = sink.close().await; return }
                        if let Ok(mut frame) = serde_json::from_str::<Value>(&text) {
                            if frame.get("type").and_then(Value::as_str) == Some("hello") {
                                wait = 1;
                                status(&app, &pairing.url, "online", "");
                                learn_machine(&app, &pairing.url, &frame);
                            }
                            if let Some(said) = frame.as_object_mut() {
                                said.insert("computer_url".into(), json!(pairing.url));
                            }
                            let _ = app.emit("frame", frame);
                        }
                    }
                    Some(Ok(Message::Close(close))) => {
                        refused = close.is_some_and(|c| c.code == CloseCode::Library(4401));
                        break;
                    }
                    Some(Ok(_)) => {}
                    Some(Err(_)) | None => break,
                },
                out = outbox.recv() => match out {
                    Some(text) => if sink.send(Message::text(text)).await.is_err() { break },
                    None => return,
                },
                _ = ping.tick() => if sink.send(Message::text(r#"{"type":"ping"}"#)).await.is_err() { break },
                _ = check.tick() => if !current() { let _ = sink.close().await; return },
            }
        }
        if !current() { return }
        if refused {
            status(&app, &pairing.url, "refused", "That Vision didn't accept the key.");
            return;
        }
        status(&app, &pairing.url, "offline", "");
        tokio::time::sleep(Duration::from_secs(wait)).await;
        wait = (wait * 2).min(15);
    }
}

fn start(app: &AppHandle, pairing: Pairing) {
    let link = app.state::<Link>();
    let generation = link.generation.fetch_add(1, Ordering::SeqCst) + 1;
    let (tx, rx) = mpsc::unbounded_channel();
    *link.outbox.lock().unwrap() = Some(tx);
    *link.pairing.lock().unwrap() = Some(pairing.clone());
    tauri::async_runtime::spawn(run_socket(app.clone(), pairing, generation, rx));
}

/// The saved pairing, without its key: what the window shows before it connects.
#[tauri::command]
fn saved(app: AppHandle) -> Option<Value> {
    load_pairing(&app).map(|p| json!({"url": p.url, "name": p.name}))
}

/// Every saved computer, without keys, the current one marked: the sidebar's list and Settings › Computers.
#[tauri::command]
fn computers(app: AppHandle) -> Value {
    let all = load_computers(&app);
    json!(all.list.iter().map(|p| json!({"url": p.url, "name": p.name, "machine": p.machine, "current": p.url == all.current})).collect::<Vec<_>>())
}

/// Talk to another saved computer instead: a chat on it was opened, or a new one is to run there.
#[tauri::command]
fn switch_computer(app: AppHandle, url: String) -> Result<(), String> {
    let mut all = load_computers(&app);
    let pairing = all.list.iter().find(|p| p.url == url).cloned().ok_or("That computer isn't saved here.")?;
    all.current = url;
    save_computers(&app, &all)?;
    start(&app, pairing);
    Ok(())
}

/// Call a saved computer (the current one when no `url`) something of this window's own, as the phone lets you
/// ("" goes back to the name it gives itself). The socket stays up.
#[tauri::command]
fn rename_computer(app: AppHandle, url: Option<String>, name: String) -> Result<(), String> {
    let mut all = load_computers(&app);
    let url = url.unwrap_or_else(|| all.current.clone());
    let name = name.trim().to_string();
    all.find_mut(&url).ok_or("That computer isn't saved here.")?.name = name.clone();
    save_computers(&app, &all)?;
    if let Some(live) = app.state::<Link>().pairing.lock().unwrap().as_mut().filter(|p| p.url == url) {
        live.name = name;
    }
    Ok(())
}

/// A saved computer's key (the current one's when no `url`), for Settings to show when asked.
#[tauri::command]
fn saved_key(app: AppHandle, url: Option<String>) -> Option<String> {
    let all = load_computers(&app);
    let url = url.unwrap_or_else(|| all.current.clone());
    all.list.into_iter().find(|p| p.url == url).map(|p| p.token)
}

/// Connect with the saved pairing (on start-up).
#[tauri::command]
fn resume(app: AppHandle) -> bool {
    match load_pairing(&app) {
        Some(p) => {
            start(&app, p);
            true
        }
        None => false,
    }
}

/// A `vision serve` running on this computer, found from the files it leaves: its address and key.
#[tauri::command]
fn local_vision() -> Option<Value> {
    let home = dirs::home_dir()?;
    let env_dir = |var: &str, fallback: &str| {
        std::env::var_os(var).map(PathBuf::from).filter(|p| p.is_absolute()).unwrap_or_else(|| home.join(fallback))
    };
    let serve: Value = serde_json::from_str(
        &std::fs::read_to_string(env_dir("XDG_STATE_HOME", ".local/state").join("vision/serve.json")).ok()?,
    )
    .ok()?;
    let url = serve.get("url")?.as_str()?.to_string();
    let token = std::fs::read_to_string(env_dir("XDG_CONFIG_HOME", ".config").join("vision/remote_token")).ok()?;
    let token = token.trim();
    (!token.is_empty()).then(|| json!({"url": url, "token": token}))
}

/// Pair with a Vision (address and key, or a pasted pairing code), keep it beside the others, and connect to it.
/// One already saved gets the new key; a name given it here is kept over the one the code carries.
#[tauri::command]
fn pair(app: AppHandle, url: String, token: String, name: Option<String>, stay: Option<bool>) -> Result<String, String> {
    let url = normalize(&url).ok_or("Give it an address.")?;
    let token = token.trim().to_string();
    if token.is_empty() {
        return Err("Give it the key.".into());
    }
    let mut all = load_computers(&app);
    let pairing = match all.find_mut(&url) {
        Some(known) => {
            known.token = token;
            if known.name.is_empty() {
                known.name = name.unwrap_or_default();
            }
            known.clone()
        }
        None => {
            let p = Pairing { url: url.clone(), token, name: name.unwrap_or_default(), machine: String::new() };
            all.list.push(p.clone());
            p
        }
    };
    // One added beside the one in use is only saved: the window stays with that one.
    let beside = stay.unwrap_or(false) && all.current != url && all.list.iter().any(|p| p.url == all.current);
    if !beside {
        all.current = url.clone();
    }
    save_computers(&app, &all)?;
    if !beside {
        start(&app, pairing);
    }
    Ok(url)
}

/// Forget a saved computer (the current one when no `url`): its address and key go. Forgetting the current one
/// closes the socket; the window then switches to another or asks for one.
#[tauri::command]
fn forget(app: AppHandle, url: Option<String>) -> Result<(), String> {
    let mut all = load_computers(&app);
    let url = url.unwrap_or_else(|| all.current.clone());
    all.list.retain(|p| p.url != url);
    if all.current == url {
        all.current = String::new();
        hang_up(&app);
    }
    save_computers(&app, &all)
}

/// Send a frame over the socket (`message`, `answer`, `cancel`, `new`, …).
#[tauri::command]
fn send(link: State<'_, Link>, frame: Value) -> Result<(), String> {
    let outbox = link.outbox.lock().unwrap();
    let tx = outbox.as_ref().ok_or("Not connected.")?;
    tx.send(frame.to_string()).map_err(|_| "Not connected.".to_string())
}

/// One HTTP call to the paired Vision: the JSON it answers. The error is its no (`refused`), or a string when none came.
#[tauri::command]
async fn http(
    link: State<'_, Link>,
    method: String,
    path: String,
    query: Option<HashMap<String, String>>,
    body: Option<Value>,
) -> Result<Value, Value> {
    let pairing = link.pairing.lock().unwrap().clone().ok_or("Not paired.")?;
    call(&link.http, &pairing, &method, &path, query, body).await
}

/// `http` to a saved computer by its address, whichever one the window talks to.
#[tauri::command]
async fn computer_http(
    app: AppHandle,
    link: State<'_, Link>,
    url: String,
    method: String,
    path: String,
    query: Option<HashMap<String, String>>,
    body: Option<Value>,
) -> Result<Value, Value> {
    let pairing = saved_computer(&app, &url)?;
    let answer = call(&link.http, &pairing, &method, &path, query, body).await?;
    if path == "health" {
        learn_machine(&app, &url, &answer);
    }
    Ok(answer)
}

/// Let the Conductor of one saved computer (`home`) work on another (`other`) too: what the first answers, as from `http`.
/// The other's key goes from here to there and never to the page.
#[tauri::command]
async fn link_computer(app: AppHandle, link: State<'_, Link>, home: String, other: String) -> Result<Value, Value> {
    link_computers(&link.http, &saved_computer(&app, &home)?, &saved_computer(&app, &other)?).await
}

fn saved_computer(app: &AppHandle, url: &str) -> Result<Pairing, String> {
    load_computers(app).list.into_iter().find(|p| p.url == url).ok_or("That computer isn't saved here.".into())
}

/// Ask `other` where it can be reached, then `home` to link it there. When either gives no answer the error says which
/// (`silent`), for the page has the names.
async fn link_computers(client: &reqwest::Client, home: &Pairing, other: &Pairing) -> Result<Value, Value> {
    let silent = |who: &'static str| move |e: Value| if e.is_object() { e } else { json!({ "silent": who, "detail": e }) };
    let pairing = call(client, other, "GET", "pairing", None, None).await.map_err(silent("other"))?;
    let own = |key: &str| pairing.get(key).and_then(Value::as_str).unwrap_or_default();
    let urls = reachable([other.url.as_str(), own("url"), own("local")]);
    if urls.is_empty() {
        return Err(json!({ "silent": "address" }));
    }
    let mut body = json!({ "urls": urls, "token": other.token });
    if !other.name.is_empty() {
        body["name"] = json!(other.name);
    }
    call(client, home, "POST", "conductor/computers", None, Some(body)).await.map_err(silent("home"))
}

/// The addresses another computer can reach: none that mean "this very computer", and each once.
fn reachable<'a>(addresses: impl IntoIterator<Item = &'a str>) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for address in addresses {
        let Some(url) = normalize(address) else { continue };
        let Some(host) = reqwest::Url::parse(&url).ok().and_then(|u| u.host_str().map(|h| h.trim_matches(['[', ']']).to_lowercase())) else { continue };
        let itself = host.parse::<std::net::IpAddr>().map_or(host == "localhost" || host.ends_with(".localhost"), |ip| {
            ip.is_loopback() || ip.is_unspecified()
        });
        if !itself && !out.contains(&url) {
            out.push(url);
        }
    }
    out
}

/// One HTTP call to a Vision with its key: the JSON it answers, its no (`refused`), or a string when no answer came.
async fn call(
    client: &reqwest::Client,
    pairing: &Pairing,
    method: &str,
    path: &str,
    query: Option<HashMap<String, String>>,
    body: Option<Value>,
) -> Result<Value, Value> {
    let method = reqwest::Method::from_bytes(method.to_uppercase().as_bytes()).map_err(|e| e.to_string())?;
    let wait = answer_wait(&method, path);
    let base = proven::route(&pairing.url, &pairing.token).await?;
    let mut req = client
        .request(method, format!("{}/{}", base, path.trim_start_matches('/')))
        .bearer_auth(&pairing.token)
        .timeout(wait);
    if let Some(query) = query {
        req = req.query(&query);
    }
    if let Some(body) = body {
        req = req.json(&body);
    }
    let resp = req.send().await.map_err(|e| e.to_string())?;
    let code = resp.status();
    let data: Value = resp.json().await.unwrap_or(Value::Null);
    if !code.is_success() {
        return Err(refused(code.as_u16(), &data));
    }
    Ok(data)
}

/// Upload a file to the paired Vision (POST /upload): the bytes are the call's raw body and its name the
/// `x-name` header (URI-encoded). Answers the path on that computer, for the message's `images`.
#[tauri::command]
async fn upload(link: State<'_, Link>, request: tauri::ipc::Request<'_>) -> Result<String, String> {
    let tauri::ipc::InvokeBody::Raw(bytes) = request.body() else { return Err("No file.".into()) };
    let name = request.headers().get("x-name").and_then(|v| v.to_str().ok()).unwrap_or("file");
    send_upload(&link, percent_decode(name), bytes.clone()).await
}

/// A file dropped on the window (its path, from the native drop: WebKitGTK hands the page no files from a
/// file manager) sent up like the paperclip's.
#[tauri::command]
async fn upload_path(link: State<'_, Link>, path: String) -> Result<Value, String> {
    let file = std::path::PathBuf::from(&path);
    if file.is_dir() {
        return Err(format!("{} is a folder.", file.display()));
    }
    let bytes = tauri::async_runtime::spawn_blocking({ let f = file.clone(); move || std::fs::read(f) })
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| format!("{}: {e}", file.display()))?;
    let name = file.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "file".into());
    Ok(json!({"name": name, "path": send_upload(&link, name.clone(), bytes).await?}))
}

/// What a paste brings that the page can't read itself: a picture on the clipboard (a screenshot; WebKitGTK
/// gives the page none) or files copied in a file manager. Each is uploaded; `[]` when the clipboard has neither.
#[tauri::command]
async fn paste_files(link: State<'_, Link>) -> Result<Value, String> {
    let found = tauri::async_runtime::spawn_blocking(clipboard_files).await.map_err(|e| e.to_string())??;
    let mut out = Vec::new();
    for (name, bytes) in found {
        out.push(json!({"name": name, "path": send_upload(&link, name.clone(), bytes).await?}));
    }
    Ok(Value::Array(out))
}

/// The clipboard's files (copied in a file manager: `file://` URIs) or else its picture, as PNG.
fn clipboard_files() -> Result<Vec<(String, Vec<u8>)>, String> {
    let mut board = arboard::Clipboard::new().map_err(|e| format!("The clipboard can't be read: {e}"))?;
    if let Ok(paths) = board.get().file_list() {
        let files: Vec<(String, Vec<u8>)> = paths
            .into_iter()
            .filter(|p| p.is_file())
            .filter_map(|p| Some((p.file_name()?.to_string_lossy().into_owned(), std::fs::read(&p).ok()?)))
            .collect();
        if !files.is_empty() {
            return Ok(files);
        }
    }
    match board.get_image() {
        Ok(img) => Ok(vec![("pasted image.png".into(), png_of(img.width as u32, img.height as u32, &img.bytes)?)]),
        Err(_) => Ok(Vec::new()),
    }
}

/// RGBA pixels as a PNG.
fn png_of(width: u32, height: u32, rgba: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    {
        let mut enc = png::Encoder::new(&mut out, width, height);
        enc.set_color(png::ColorType::Rgba);
        enc.set_depth(png::BitDepth::Eight);
        let mut w = enc.write_header().map_err(|e| e.to_string())?;
        w.write_image_data(rgba).map_err(|e| e.to_string())?;
    }
    Ok(out)
}

async fn send_upload(link: &Link, name: String, bytes: Vec<u8>) -> Result<String, String> {
    let pairing = link.pairing.lock().unwrap().clone().ok_or("Not paired.")?;
    let part = reqwest::multipart::Part::bytes(bytes).file_name(name);
    let base = proven::route(&pairing.url, &pairing.token).await?;
    let resp = link
        .http
        .post(format!("{base}/upload"))
        .bearer_auth(&pairing.token)
        .multipart(reqwest::multipart::Form::new().part("file", part))
        .timeout(Duration::from_secs(300))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    let code = resp.status();
    let data: Value = resp.json().await.unwrap_or(Value::Null);
    if !code.is_success() {
        return Err(data.get("detail").and_then(Value::as_str).map(str::to_string).unwrap_or(format!("HTTP {}", code.as_u16())));
    }
    data.get("path").and_then(Value::as_str).map(str::to_string).ok_or("The upload came back without a path.".into())
}

fn percent_decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let Ok(b) = u8::from_str_radix(&s[i + 1..i + 3], 16) {
                out.push(b);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// A file from the paired Vision as raw bytes (a reply's picture from GET /image, an upload's thumbnail).
#[tauri::command]
async fn fetch_bytes(link: State<'_, Link>, path: String, query: Option<HashMap<String, String>>) -> Result<tauri::ipc::Response, String> {
    let pairing = link.pairing.lock().unwrap().clone().ok_or("Not paired.")?;
    let base = proven::route(&pairing.url, &pairing.token).await?;
    let mut req = link
        .http
        .get(format!("{}/{}", base, path.trim_start_matches('/')))
        .bearer_auth(&pairing.token)
        .timeout(Duration::from_secs(60));
    if let Some(query) = query {
        req = req.query(&query);
    }
    let resp = req.send().await.map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        return Err(format!("HTTP {}", resp.status().as_u16()));
    }
    Ok(tauri::ipc::Response::new(resp.bytes().await.map_err(|e| e.to_string())?.to_vec()))
}

/// The kinds of file a reply's link opens in the app that owns them. A list of what is safe, not of what isn't:
/// opening a script or a program runs it (on Windows a `.js` or `.py` as well), and a reply can hold a link that
/// came from a page or a file the model read.
const OPENS: &[&str] = &[
    "pdf", "txt", "md", "log", "csv", "tsv", "json", "html", "htm", "rtf", "epub", "docx", "xlsx", "pptx", "odt", "ods", "odp",
    "png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "svg", "tif", "tiff", "psd",
    "mp3", "wav", "ogg", "oga", "opus", "m4a", "aac", "flac", "mp4", "mov", "m4v", "webm", "mkv", "avi",
];

/// The file a link names, on this computer: absolute, `~` read as the home folder, and none on another
/// machine (`\\server\share`, which Windows would sign in to just by looking).
fn linked_file(path: &str, home: Option<std::path::PathBuf>) -> Option<std::path::PathBuf> {
    let path = match path.strip_prefix('~') {
        Some(rest) if rest.starts_with(['/', '\\']) => home?.join(rest.trim_start_matches(['/', '\\'])),
        _ => std::path::PathBuf::from(path),
    };
    let text = path.to_string_lossy().replace('\\', "/");
    if !path.is_absolute() || text.starts_with("//") {
        return None;
    }
    // Explorer takes only its own separators.
    Some(if cfg!(windows) { text.replace('/', "\\").into() } else { path })
}

fn opens(path: &std::path::Path) -> bool {
    path.is_file() && path.extension().and_then(|e| e.to_str()).is_some_and(|e| OPENS.contains(&e.to_lowercase().as_str()))
}

/// Open a file a reply links to in its usual app, or show it in its folder when it isn't one of `OPENS`.
#[tauri::command]
fn open_file(app: AppHandle, path: String) -> Result<(), String> {
    use tauri_plugin_opener::OpenerExt;
    let file = linked_file(&path, dirs::home_dir()).ok_or("That isn't a file on this computer.")?;
    if !file.exists() {
        return Err("it isn't there any more.".into());
    }
    let opener = app.opener();
    if opens(&file) { opener.open_path(file.to_string_lossy(), None::<&str>) } else { opener.reveal_item_in_dir(&file) }.map_err(|e| e.to_string())
}

/// One piece of a reply in Vision's voice (POST /speak), as WAV bytes for the page to play.
#[tauri::command]
async fn speak(link: State<'_, Link>, text: String) -> Result<tauri::ipc::Response, String> {
    let pairing = link.pairing.lock().unwrap().clone().ok_or("Not paired.")?;
    let base = proven::route(&pairing.url, &pairing.token).await?;
    let resp = link
        .http
        .post(format!("{base}/speak"))
        .bearer_auth(&pairing.token)
        .json(&json!({"text": text, "spoken": true}))
        .timeout(Duration::from_secs(180)) // the first line after a start waits for the voice to load
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if resp.status().as_u16() == 503 {
        return Err("The voice is off on that computer.".into());
    }
    if !resp.status().is_success() {
        return Err(format!("HTTP {}", resp.status().as_u16()));
    }
    Ok(tauri::ipc::Response::new(resp.bytes().await.map_err(|e| e.to_string())?.to_vec()))
}

/// How the system wants windows to look: `os` (the page styles itself after it), `scheme` ("dark",
/// "light" or null for no preference) and `accent` ("#rrggbb" or null). On macOS the web view follows
/// the system by itself; on Linux both come from the desktop portal, and changes arrive as `appearance`.
#[tauri::command]
fn appearance() -> Value {
    #[cfg(target_os = "linux")]
    let (scheme, accent) = portal::read();
    #[cfg(not(target_os = "linux"))]
    let (scheme, accent): (Option<String>, Option<String>) = (None, None);
    json!({"os": std::env::consts::OS, "scheme": scheme, "accent": accent})
}

/// The window's frame in the page's light or dark. `pinned` is Settings' choice ("light" or "dark"), or
/// null to follow the system; `dark` is what the page shows either way. On Windows 11 the title bar also
/// takes the page's backdrop colour, so it reads as part of the window rather than a strip above it.
#[tauri::command]
fn title_bar(window: tauri::WebviewWindow, pinned: Option<String>, dark: bool) {
    let theme = match pinned.as_deref() {
        Some("dark") => Some(tauri::Theme::Dark),
        Some("light") => Some(tauri::Theme::Light),
        _ => None,
    };
    let _ = window.set_theme(theme);
    #[cfg(windows)]
    if let Ok(hwnd) = window.hwnd() {
        caption::paint(hwnd.0 as isize, dark);
    }
}

#[cfg(windows)]
mod caption {
    #[link(name = "dwmapi")]
    unsafe extern "system" {
        fn DwmSetWindowAttribute(hwnd: isize, attribute: u32, value: *const u32, size: u32) -> i32;
    }
    const CAPTION_COLOR: u32 = 35;  // DWMWA_CAPTION_COLOR, Windows 11 only: Windows 10 ignores both
    const TEXT_COLOR: u32 = 36;     // DWMWA_TEXT_COLOR

    /// COLORREF is 0x00BBGGRR.
    const fn bgr(rgb: u32) -> u32 {
        ((rgb & 0xff) << 16) | (rgb & 0xff00) | ((rgb >> 16) & 0xff)
    }

    /// The backdrop's base and the text colour, as in styles.css.
    pub fn paint(hwnd: isize, dark: bool) {
        let (fill, text) = if dark { (0x0e0c15, 0xeeeaf8) } else { (0xeeecf6, 0x1d1a2b) };
        for (attribute, rgb) in [(CAPTION_COLOR, fill), (TEXT_COLOR, text)] {
            let value = bgr(rgb);
            unsafe { DwmSetWindowAttribute(hwnd, attribute, &value, 4) };
        }
    }
}

#[cfg(target_os = "linux")]
mod portal {
    use super::*;
    use zbus::blocking::{Connection, Proxy};
    use zbus::zvariant::{OwnedValue, Value};

    fn proxy(conn: &Connection) -> zbus::Result<Proxy<'_>> {
        Proxy::new(conn, "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Settings")
    }

    /// The setting itself: some portals wrap ReadOne's answer in one variant more.
    fn setting(conn: &Connection, key: &str) -> Option<Value<'static>> {
        let reply: OwnedValue = proxy(conn).ok()?.call("ReadOne", &("org.freedesktop.appearance", key)).ok()?;
        let mut value: Value<'static> = reply.try_into().ok()?;
        while let Value::Value(inner) = value {
            value = *inner;
        }
        Some(value)
    }

    pub fn read() -> (Option<String>, Option<String>) {
        let Ok(conn) = Connection::session() else { return (None, None) };
        let scheme = match setting(&conn, "color-scheme") {
            Some(Value::U32(1)) => Some("dark".to_string()),
            Some(Value::U32(2)) => Some("light".to_string()),
            _ => None,
        };
        let accent = match setting(&conn, "accent-color") {
            Some(Value::Structure(rgb)) => {
                let parts: Vec<f64> = rgb.fields().iter().filter_map(|v| if let Value::F64(x) = v { Some(*x) } else { None }).collect();
                // Out of range means the user set none.
                (parts.len() == 3 && parts.iter().all(|x| (0.0..=1.0).contains(x))).then(|| {
                    let c = |x: f64| (x * 255.0).round() as u8;
                    format!("#{:02x}{:02x}{:02x}", c(parts[0]), c(parts[1]), c(parts[2]))
                })
            }
            _ => None,
        };
        (scheme, accent)
    }

    /// Tell the page whenever the appearance settings change (a theme switch while the app is open).
    pub fn watch(app: AppHandle) {
        std::thread::spawn(move || {
            let Ok(conn) = Connection::session() else { return };
            let Ok(proxy) = proxy(&conn) else { return };
            let Ok(changes) = proxy.receive_signal("SettingChanged") else { return };
            for msg in changes {
                let Ok((namespace, _key, _value)) = msg.body().deserialize::<(String, String, OwnedValue)>() else { continue };
                if namespace == "org.freedesktop.appearance" {
                    let _ = app.emit("appearance", appearance());
                }
            }
        });
    }
}

/// The menu bar. Items with an id reach the page as a `menu` event carrying it.
fn menu<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<Menu<R>> {
    let item = |id: &str, label: &str, keys: &str| MenuItemBuilder::with_id(id, label).accelerator(keys).build(app);
    let new_chat = item("new_chat", "New Chat", "CmdOrCtrl+N")?;
    let settings = item("settings", "Settings…", "CmdOrCtrl+,")?;
    let connect = MenuItemBuilder::with_id("connect", "Connect to Another Computer…").build(app)?;
    let search = item("search", "Search Chats", "CmdOrCtrl+K")?;
    let find = item("find", "Find in Chat", "CmdOrCtrl+F")?;
    let sidebar = item("toggle_sidebar", "Toggle Sidebar", "CmdOrCtrl+B")?;
    // Off until the page says this Vision has one (`set_conductor`).
    let conductor = MenuItemBuilder::with_id("conductor", "Conductor").accelerator("CmdOrCtrl+J").enabled(false).build(app)?;
    let board = item("agents", "All Activity", "CmdOrCtrl+Shift+A")?;
    let coming = item("scheduled", "Coming Up", "CmdOrCtrl+Shift+L")?;
    let usage = item("usage", "Usage", "CmdOrCtrl+Shift+U")?;
    let model = item("model", "Change Model…", "CmdOrCtrl+Shift+M")?;
    let stop = item("stop", "Stop Reply", "CmdOrCtrl+.")?;
    let terminal = item("open_terminal", "Open in Terminal", "CmdOrCtrl+Shift+T")?;

    let mut file = SubmenuBuilder::new(app, "File").item(&new_chat).separator().item(&connect);
    let edit = SubmenuBuilder::new(app, "Edit").undo().redo().separator().cut().copy().paste().select_all().separator().item(&find).build()?;
    let view = SubmenuBuilder::new(app, "View").item(&conductor).item(&board).item(&coming).item(&usage).separator().item(&sidebar).item(&search).separator().fullscreen().build()?;
    let chat = SubmenuBuilder::new(app, "Chat").item(&model).item(&stop).separator().item(&terminal).build()?;
    let window = SubmenuBuilder::new(app, "Window").minimize().maximize().separator().close_window().build()?;

    if cfg!(target_os = "macos") {
        let vision = SubmenuBuilder::new(app, "Vision")
            .about(None)
            .separator()
            .item(&settings)
            .separator()
            .services()
            .separator()
            .hide()
            .hide_others()
            .show_all()
            .separator()
            .quit()
            .build()?;
        Menu::with_items(app, &[&vision, &file.build()?, &edit, &view, &chat, &window])
    } else {
        file = file.separator().item(&settings).separator().quit();
        Menu::with_items(app, &[&file.build()?, &edit, &view, &chat])
    }
}

// ---------------------------------------------------------------- setting Vision up on this computer
//
// The first run on a computer without Vision installs it, keeps `vision serve` running and signs in to a
// subscription. The page asks for an action by name; the commands come from here or from Vision itself
// (`vision provider status --json`), never from the page.

#[cfg(not(windows))]
const INSTALL: &str = "curl -fsSL https://raw.githubusercontent.com/vision-sAi/vision/master/install.sh | sh";
#[cfg(windows)]
const INSTALL: &str = "irm https://raw.githubusercontent.com/vision-sAi/vision/master/install.ps1 | iex";
/// Before INSTALL when Git was ticked too: the installer can't ask here, so this answers it (install.ps1).
const WITH_GIT: &str = "$env:VISION_INSTALL_GIT = '1'; ";

/// What goes before a quoted program: PowerShell takes a quoted string for a value unless `&` calls it.
const CALL: &str = if cfg!(windows) { "& " } else { "" };
const PATH_SEPARATOR: char = if cfg!(windows) { ';' } else { ':' };

fn vision_bin() -> Option<PathBuf> {
    let bin = dirs::home_dir()?.join(if cfg!(windows) { ".local/bin/vision.cmd" } else { ".local/bin/vision" });
    bin.exists().then_some(bin)
}

/// A command through the user's login shell, so it finds what their terminal would (npm, a CLI just installed).
fn shell(command: &str) -> std::process::Command {
    #[cfg(not(windows))]
    let mut cmd = {
        let sh = std::env::var("SHELL").ok().filter(|s| !s.is_empty()).unwrap_or_else(|| "/bin/sh".into());
        let mut cmd = std::process::Command::new(sh);
        cmd.arg("-l").arg("-c").arg(command);
        cmd
    };
    #[cfg(windows)]
    let mut cmd = {
        use std::os::windows::process::CommandExt;
        // By its full path, so a PATH without System32 can't stop it starting.
        let powershell = std::env::var_os("SystemRoot")
            .map(|root| PathBuf::from(root).join(r"System32\WindowsPowerShell\v1.0\powershell.exe"))
            .filter(|p| p.exists())
            .unwrap_or_else(|| "powershell".into());
        let mut cmd = std::process::Command::new(powershell);
        cmd.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command]);
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: its output comes to the app
        cmd
    };
    // From home, not the app's own folder: inside an AppImage that is its mount, gone once it updates.
    if let Some(home) = dirs::home_dir() {
        cmd.current_dir(home);
    }
    for (key, value) in child_env(std::env::vars(), dirs::home_dir().as_deref(), &saved_path()) {
        match value {
            Some(v) => cmd.env(key, v),
            None => cmd.env_remove(key),
        };
    }
    cmd
}

/// What a command run from the app gets changed in its environment: `(name, Some(value))` to set,
/// `(name, None)` to remove.
///
/// An AppImage's launcher points PYTHONHOME, PYTHONPATH, LD_LIBRARY_PATH, GTK's and GIO's variables and
/// PATH into the AppImage's own mount (`APPDIR`), for the app. Passed on, they break what the app runs:
/// Python looks for itself in the mount and dies before its first line (`vision upgrade` stopped with
/// "<no Python frame>"). An AppImage that updated itself starts the new one from the old, so the variables
/// can point into an earlier mount too, still mounted while that copy runs: git then loaded its bundled
/// OpenSSL and `vision upgrade` couldn't reach GitHub. So every AppImage mount counts (`<tmp>/.mount_*`, the
/// folder APPDIR is in). A variable pointing only into mounts goes, a list keeps its other entries,
/// and the launcher's PYTHONDONTWRITEBYTECODE goes with them. PATH also loses Vision's shims (they stop
/// `claude` and the like inside a Vision turn, and an app started from one would inherit them) and starts
/// with ~/.local/bin, where Vision installs itself.
///
/// On Windows the Path Windows keeps for the computer and the user (`saved`, from saved_path) comes next,
/// before what the app inherited: an app started from a shell keeps that shell's PATH, and one started from
/// Git Bash in a Vision chat had no System32 or PowerShell on it, so `vision upgrade` stopped with
/// FileNotFoundError. A terminal opened now starts with the saved one, so what the app runs does too.
fn child_env(vars: impl Iterator<Item = (String, String)>, home: Option<&std::path::Path>, saved: &[String]) -> Vec<(String, Option<String>)> {
    let vars: Vec<(String, String)> = vars.collect();
    let get = |k: &str| vars.iter().find(|(n, _)| n == k).map(|(_, v)| v.clone());
    let appdir = get("APPDIR").filter(|d| !d.is_empty()).map(|d| d.trim_end_matches('/').to_string());
    // Any AppImage's mount, this one's or an earlier copy's: `/tmp/.mount_VisionAB12` → `/tmp/.mount_`.
    let mounts = appdir.as_deref().and_then(|d| d.rfind("/.mount_").map(|i| d[..i + "/.mount_".len()].to_string()));
    let inside = |entry: &str| {
        appdir.as_deref().is_some_and(|d| entry == d || entry.starts_with(&format!("{d}/")))
            || mounts.as_deref().is_some_and(|m| entry.starts_with(m))
    };
    let mut out = Vec::new();
    if appdir.is_some() {
        for (name, value) in &vars {
            if name == "PATH" || !value.split(':').any(|e| inside(e)) {
                continue;
            }
            let kept: Vec<&str> = value.split(':').filter(|e| !e.is_empty() && !inside(e)).collect();
            let listed = value.contains(':') && !kept.is_empty() && name != "PYTHONHOME";
            out.push((name.clone(), listed.then(|| kept.join(":"))));
        }
        out.push(("APPDIR".into(), None));
        out.push(("PYTHONDONTWRITEBYTECODE".into(), None));
    }
    // Windows names it `Path`, and its variables ignore case: an exact match found nothing there, so every
    // command the app ran (`vision service install` too, which saves it for good) had only ~/.local/bin.
    let path = if cfg!(windows) {
        vars.iter().find(|(n, _)| n.eq_ignore_ascii_case("PATH")).map(|(_, v)| v.clone())
    } else {
        get("PATH")
    }
    .unwrap_or_default();
    let mut entries: Vec<String> = home.map(|h| h.join(".local/bin").display().to_string()).into_iter().collect();
    for e in saved.iter().map(String::as_str).chain(path.split(PATH_SEPARATOR)) {
        let shims = e.replace('\\', "/").trim_end_matches('/').ends_with("vision/shims");
        if e.is_empty() || inside(e) || shims || entries.iter().any(|x| x == e) {
            continue;
        }
        entries.push(e.to_string());
    }
    out.push(("PATH".into(), Some(entries.join(&PATH_SEPARATOR.to_string()))));
    out
}

/// The Path Windows keeps in the registry, the computer's then the user's, with `%VARS%` filled in: what a
/// terminal opened now starts with. Empty elsewhere, where the login shell sets PATH up itself.
fn saved_path() -> Vec<String> {
    #[cfg(windows)]
    {
        use winreg::RegKey;
        use winreg::enums::{HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE};
        let read = |root, key: &str| {
            RegKey::predef(root).open_subkey(key).and_then(|k| k.get_value::<String, _>("Path")).unwrap_or_default()
        };
        let machine = read(HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment");
        let user = read(HKEY_CURRENT_USER, "Environment");
        format!("{machine};{user}").split(';').filter(|e| !e.is_empty()).map(expand).collect()
    }
    #[cfg(not(windows))]
    Vec::new()
}

/// `%NAME%` replaced by that variable's value (a saved Path often holds `%USERPROFILE%\...`); unknown ones stay.
#[cfg_attr(not(windows), allow(dead_code))]
fn expand(entry: &str) -> String {
    let mut out = String::new();
    let mut rest = entry;
    while let Some(start) = rest.find('%') {
        let Some(len) = rest[start + 1..].find('%') else { break };
        let name = &rest[start + 1..start + 1 + len];
        out.push_str(&rest[..start]);
        match std::env::var(name).ok().filter(|_| !name.is_empty()) {
            Some(v) => out.push_str(&v),
            None => out.push_str(&rest[start..start + len + 2]),
        }
        rest = &rest[start + len + 2..];
    }
    out.push_str(rest);
    out
}

fn quote(arg: &str) -> String {
    if cfg!(windows) {
        return format!("'{}'", arg.replace('\'', "''"));
    }
    format!("'{}'", arg.replace('\'', "'\\''"))
}

/// Whether one of `dirs` holds `program`. Not `exists`: winget is an app alias, a link that can't be followed.
fn holds(dirs: &[String], program: &str) -> bool {
    dirs.iter().any(|d| std::path::Path::new(d).join(program).symlink_metadata().is_ok())
}

/// Whether the first run can offer Git: Windows without it, and with the winget that installs it.
fn git_offered() -> bool {
    if !cfg!(windows) {
        return false;
    }
    let path = child_env(std::env::vars(), dirs::home_dir().as_deref(), &saved_path()).into_iter().find(|(n, _)| n == "PATH");
    let dirs: Vec<String> = path.and_then(|(_, v)| v).unwrap_or_default().split(PATH_SEPARATOR).map(String::from).collect();
    !holds(&dirs, "git.exe") && holds(&dirs, "winget.exe")
}

/// Whether Vision is installed here, whether its server is up, and whether to offer Git with it.
#[tauri::command]
fn vision_here() -> Value {
    json!({"installed": vision_bin().is_some(), "serving": local_vision().is_some(), "os": std::env::consts::OS, "offer_git": git_offered()})
}

/// `vision provider status --json`: the subscription CLIs, installed and signed in or not.
#[tauri::command]
async fn provider_status() -> Result<Value, String> {
    let bin = vision_bin().ok_or("Vision isn't installed here.")?;
    let out = tauri::async_runtime::spawn_blocking(move || shell(&format!("{CALL}{} provider status --json", quote(&bin.display().to_string()))).output())
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())?;
    let text = String::from_utf8_lossy(&out.stdout);
    // The JSON is the last line; anything Vision said before it (a first-run note) is not.
    let line = text.lines().rev().find(|l| l.trim_start().starts_with('[')).ok_or_else(|| {
        let err = String::from_utf8_lossy(&out.stderr);
        if err.trim().is_empty() { "This Vision is too old to report its providers: update it.".to_string() } else { err.trim().to_string() }
    })?;
    serde_json::from_str(line).map_err(|e| e.to_string())
}

/// The setup steps still running, by run: the process to stop when one is cancelled.
static SETUP_PIDS: std::sync::LazyLock<Mutex<HashMap<u64, u32>>> = std::sync::LazyLock::new(|| Mutex::new(HashMap::new()));

/// Stop a setup step that is still running (a sign-in whose browser tab was closed never ends by
/// itself), with everything it started. Its `done` event follows as for any step. False when it had
/// already finished.
#[tauri::command]
fn setup_cancel(run: u64) -> bool {
    let Some(pid) = SETUP_PIDS.lock().unwrap().get(&run).copied() else { return false };
    #[cfg(windows)]
    let stopped = {
        use std::os::windows::process::CommandExt;
        // /T: the shell is only the parent; the CLI waiting on the browser is its child
        std::process::Command::new("taskkill").args(["/PID", &pid.to_string(), "/T", "/F"])
            .stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).creation_flags(0x0800_0000).status()
    };
    // the step runs in a process group of its own (setup_run), so the group is the shell and what it started
    #[cfg(not(windows))]
    let stopped = std::process::Command::new("kill").args(["-TERM", "--", &format!("-{pid}")]).status();
    stopped.is_ok_and(|s| s.success())
}

/// Run a setup step and stream what it prints as `setup` events ({run, line} then {run, done, code}):
/// `install` Vision (`name` "git": Git for Windows with it), `service` (keep `vision serve` running), `upgrade`, or a provider's `provider_install`
/// / `provider_login` (`name` says which).
#[tauri::command]
async fn setup_run(app: AppHandle, action: String, name: Option<String>) -> Result<u64, String> {
    let bin = || vision_bin().map(|b| format!("{CALL}{}", quote(&b.display().to_string()))).ok_or("Vision isn't installed here.".to_string());
    let command = match action.as_str() {
        #[cfg(windows)]
        "install" if name.as_deref() == Some("git") => format!("{WITH_GIT}{INSTALL}"),
        "install" => INSTALL.to_string(),
        "service" => format!("{} service install", bin()?),
        "upgrade" => format!("{} upgrade", bin()?),
        "provider_install" | "provider_login" => {
            let rows = provider_status().await?;
            let name = name.ok_or("Which provider?")?;
            let row = rows.as_array().and_then(|r| r.iter().find(|p| p["name"] == name.as_str())).ok_or("No such provider.")?;
            if action == "provider_install" {
                row["install_cmd"].as_str().filter(|c| !c.is_empty()).ok_or("It has no installer to run.")?.to_string()
            } else {
                let parts: Vec<String> = row["login_cmd"].as_array().ok_or("It has no sign-in.")?.iter().filter_map(|v| v.as_str()).map(quote).collect();
                format!("{CALL}{}", parts.join(" "))
            }
        }
        _ => return Err(format!("unknown step {action}")),
    };
    static RUNS: AtomicU64 = AtomicU64::new(1);
    let run = RUNS.fetch_add(1, Ordering::SeqCst);
    let mut step = shell(&command);
    #[cfg(not(windows))]
    {
        use std::os::unix::process::CommandExt;
        step.process_group(0); // its own group, so setup_cancel can stop the shell and what it started together
    }
    let mut child = step
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .map_err(|e| e.to_string())?;
    SETUP_PIDS.lock().unwrap().insert(run, child.id());
    let pipe = |reader: Box<dyn std::io::Read + Send>, app: AppHandle| {
        std::thread::spawn(move || {
            use std::io::BufRead;
            for line in std::io::BufReader::new(reader).lines().map_while(Result::ok) {
                let _ = app.emit("setup", json!({"run": run, "line": line}));
            }
        })
    };
    let out = pipe(Box::new(child.stdout.take().unwrap()), app.clone());
    let err = pipe(Box::new(child.stderr.take().unwrap()), app.clone());
    std::thread::spawn(move || {
        let code = child.wait().map(|s| s.code().unwrap_or(-1)).unwrap_or(-1);
        SETUP_PIDS.lock().unwrap().remove(&run);
        let _ = out.join();
        let _ = err.join();
        let _ = app.emit("setup", json!({"run": run, "done": true, "code": code}));
    });
    Ok(run)
}

/// How this copy was installed, for updating it: "app" (macOS), "appimage" and "installer" (Windows: the
/// updater runs the new setup, which closes this copy and opens the new one) replace themselves; a
/// "package" (rpm, deb) is updated by downloading the new one; "dev" is a build from source.
#[tauri::command]
fn install_kind() -> &'static str {
    if cfg!(debug_assertions) {
        "dev"
    } else if cfg!(target_os = "macos") {
        "app"
    } else if cfg!(windows) {
        "installer"
    } else if std::env::var_os("APPIMAGE").is_some() {
        "appimage"
    } else {
        "package"
    }
}

/// Whether closing the window leaves Vision in the tray (Settings; on unless switched off), and the tray's
/// status line and activity item, when there is a tray to keep them in.
struct Tray {
    keep: AtomicBool,
    present: AtomicBool,
    status: Mutex<Option<MenuItem<tauri::Wry>>>,
    board: Mutex<Option<MenuItem<tauri::Wry>>>,
}

fn show_window(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

/// What an item of the tray's menu has the page do. "activity" only ever shows it: whoever picks it here can't see whether
/// it is on screen already, so it isn't the menu bar's and the shortcut's "agents", which puts it away again.
fn tray_action(id: &str) -> Option<&'static str> {
    match id {
        "tray_new_chat" => Some("new_chat"),
        "tray_agents" => Some("activity"),
        _ => None,
    }
}

/// The icon in the panel: a click brings the window back; its menu opens it, starts a chat, shows the
/// agents, says what they're up to and quits.
fn tray(app: &AppHandle) -> tauri::Result<()> {
    let show = MenuItemBuilder::with_id("tray_show", "Show Vision").build(app)?;
    let new_chat = MenuItemBuilder::with_id("tray_new_chat", "New Chat").build(app)?;
    let board = MenuItemBuilder::with_id("tray_agents", "All Activity").build(app)?;
    let status = MenuItemBuilder::with_id("tray_status", "No agents running").enabled(false).build(app)?;
    let quit = MenuItemBuilder::with_id("tray_quit", "Quit Vision").build(app)?;
    let sep = || PredefinedMenuItem::separator(app);
    let menu = Menu::with_items(app, &[&show, &new_chat, &sep()?, &status, &board, &sep()?, &quit])?;
    let mut builder = TrayIconBuilder::with_id("vision").menu(&menu).tooltip("Vision").show_menu_on_left_click(false);
    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    builder
        .on_menu_event(|app, event| match event.id().as_ref() {
            "tray_show" => show_window(app),
            "tray_quit" => app.exit(0),
            id => {
                if let Some(action) = tray_action(id) {
                    show_window(app);
                    let _ = app.emit("menu", action);
                }
            }
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show_window(tray.app_handle());
            }
        })
        .build(app)?;
    let state = app.state::<Tray>();
    *state.status.lock().unwrap() = Some(status);
    *state.board.lock().unwrap() = Some(board);
    state.present.store(true, Ordering::SeqCst);
    Ok(())
}

/// The page's word on the agents ("1 needs you · 2 working"), for the tray's menu and tooltip.
#[tauri::command]
fn set_tray_status(app: AppHandle, tray: State<'_, Tray>, text: String) {
    let line = if text.is_empty() { "No agents running".to_string() } else { text.clone() };
    if let Some(item) = tray.status.lock().unwrap().as_ref() {
        let _ = item.set_text(&line);
    }
    if let Some(icon) = app.tray_by_id("vision") {
        let _ = icon.set_tooltip(Some(if text.is_empty() { "Vision".to_string() } else { format!("Vision · {text}") }));
    }
}

/// Whether the Vision this window talks to has a Conductor: then its menu item works, and what was All Activity is the
/// panel beside its chat.
#[tauri::command]
fn set_conductor(app: AppHandle, tray: State<'_, Tray>, on: bool) {
    let label = if on { "Activity" } else { "All Activity" };
    if let Some(item) = menu_item(&app, "conductor") {
        let _ = item.set_enabled(on);
    }
    if let Some(item) = menu_item(&app, "agents") {
        let _ = item.set_text(label);
    }
    if let Some(item) = tray.board.lock().unwrap().as_ref() {
        let _ = item.set_text(label);
    }
}

/// An item of the menu bar, by its id.
fn menu_item(app: &AppHandle, id: &str) -> Option<MenuItem<tauri::Wry>> {
    app.menu()?.items().ok()?.iter().find_map(|m| m.as_submenu()?.get(id)?.as_menuitem().cloned())
}

/// Settings' "Keep running in the tray": whether closing the window only hides it.
#[tauri::command]
fn set_keep_in_tray(tray: State<'_, Tray>, on: bool) -> bool {
    tray.keep.store(on, Ordering::SeqCst);
    tray.present.load(Ordering::SeqCst)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        // A second launch brings this one's window back instead (it may be hidden in the tray).
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| show_window(app)))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(Link::default())
        .manage(dictation::Session::default())
        .manage(preview::Tunnels::default())
        .manage(Tray { keep: AtomicBool::new(true), present: AtomicBool::new(false), status: Mutex::new(None), board: Mutex::new(None) })
        .on_window_event(|window, event| {
            // Closed with a tray to go to, the window only hides: replies, agents and their notifications go on.
            if let WindowEvent::CloseRequested { api, .. } = event {
                let tray = window.state::<Tray>();
                if tray.keep.load(Ordering::SeqCst) && tray.present.load(Ordering::SeqCst) {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .on_permission_request(|_, kind| mic::permission(kind))
        .menu(menu)
        .on_menu_event(|app, event| {
            let _ = app.emit("menu", event.id().as_ref());
        })
        .setup(|app| {
            if let Ok(folder) = app.path().app_config_dir() {
                proven::keep_in(folder); // which computers have proved themselves, across launches
            }
            // Off a Mac the menu would be a bar of its own across the top of the window, which the page's
            // sidebar and Settings already cover. Hidden, it stays attached, so its keys (Ctrl+N, Ctrl+K…) work.
            #[cfg(not(target_os = "macos"))]
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.hide_menu();
            }
            #[cfg(target_os = "linux")]
            portal::watch(app.handle().clone());
            // No tray on this desktop (stock GNOME, say): the window closes as usual.
            if let Err(e) = tray(app.handle()) {
                eprintln!("no tray icon: {e}");
            }
            // A click on a notification brings the window up; the page opens the chat it was about (main.ts).
            let handle = app.handle().clone();
            let _ = app.notification().on_action(move |_| show_window(&handle));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![saved, title_bar, computers, switch_computer, rename_computer, saved_key, resume, local_vision, pair, forget, send, http, computer_http, link_computer, appearance, upload, upload_path, paste_files, speak, fetch_bytes, open_file, set_tray_status, set_conductor, set_keep_in_tray, vision_here, provider_status, setup_run, setup_cancel, install_kind, mic::transcribe, dictation::voice_open, dictation::voice_key, preview::preview_tunnel, preview::preview_tunnel_close])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_program_is_found_only_in_a_folder_that_holds_it() {
        let dir = std::env::temp_dir().join(format!("vision-holds-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("git.exe"), "").unwrap();
        let dirs = [std::env::temp_dir().join("vision-nowhere").display().to_string(), dir.display().to_string()];
        assert!(holds(&dirs, "git.exe"));
        assert!(!holds(&dirs, "winget.exe"));
        assert!(!holds(&dirs[..1], "git.exe"));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn a_link_opens_documents_and_only_shows_what_would_run() {
        let dir = std::env::temp_dir().join(format!("vision-opens-{}", std::process::id()));
        std::fs::create_dir_all(dir.join("folder.pdf")).unwrap();
        for name in ["mix.MP3", "notes.txt", "run.bat", "tool.js", "setup.exe", "script.py", "plain"] {
            std::fs::write(dir.join(name), "").unwrap();
        }
        for name in ["mix.MP3", "notes.txt"] {
            assert!(opens(&dir.join(name)), "{name}");
        }
        for name in ["run.bat", "tool.js", "setup.exe", "script.py", "plain", "folder.pdf", "gone.pdf"] {
            assert!(!opens(&dir.join(name)), "{name}");
        }
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn a_link_names_a_file_on_this_computer() {
        let home = std::env::temp_dir();
        assert_eq!(linked_file("~/a/mix.mp3", Some(home.clone())), Some(home.join("a").join("mix.mp3")));
        for path in ["notes.txt", "../notes.txt", "//server/share/a.pdf", "\\\\server\\share\\a.pdf", "~other/a.pdf", ""] {
            assert_eq!(linked_file(path, Some(home.clone())), None, "{path}");
        }
        #[cfg(windows)]
        assert_eq!(linked_file("C:/Users/me/mix.mp3", None), Some(std::path::PathBuf::from("C:\\Users\\me\\mix.mp3")));
    }

    fn env(pairs: &[(&str, &str)]) -> Vec<(String, Option<String>)> {
        child_env(pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())), Some(std::path::Path::new("/home/me")), &[])
    }

    #[cfg(not(windows))] // Unix PATHs and sh quoting
    #[test]
    fn commands_from_an_appimage_get_none_of_its_environment() {
        let m = "/tmp/.mount_VisionAB12";
        let got = env(&[
            ("APPDIR", m),
            ("PYTHONHOME", &format!("{m}/usr/")),
            ("PYTHONPATH", &format!("{m}/usr/share/pyshared/:")),
            ("PYTHONDONTWRITEBYTECODE", "1"),
            ("LD_LIBRARY_PATH", &format!("{m}/usr/lib/:{m}/usr/lib64")),
            ("XDG_DATA_DIRS", &format!("{m}/usr/share:/usr/share")),
            ("HOME", "/home/me"),
            ("PATH", &format!("{m}/usr/bin/:/home/me/.local/share/vision/shims:/usr/bin:/home/me/.local/bin")),
        ]);
        let of = |k: &str| got.iter().find(|(n, _)| n == k).map(|(_, v)| v.clone());
        assert_eq!(of("PYTHONHOME"), Some(None), "Python finds its own home again");
        assert_eq!(of("PYTHONPATH"), Some(None));
        assert_eq!(of("PYTHONDONTWRITEBYTECODE"), Some(None));
        assert_eq!(of("LD_LIBRARY_PATH"), Some(None));
        assert_eq!(of("XDG_DATA_DIRS"), Some(Some("/usr/share".into())), "a list keeps what isn't in the mount");
        assert_eq!(of("HOME"), None, "the rest is left alone");
        assert_eq!(of("PATH"), Some(Some("/home/me/.local/bin:/usr/bin".into())), "no mount, no shims, ~/.local/bin first");
    }

    #[cfg(not(windows))] // Unix PATHs and sh quoting
    #[test]
    fn an_earlier_copys_mount_goes_too() {
        let (now, old) = ("/tmp/.mount_VisionNOW1", "/tmp/.mount_VisionOLD2");
        let got = env(&[
            ("APPDIR", now),
            ("LD_LIBRARY_PATH", &format!("{old}/usr/lib/:{old}/usr/lib64")),
            ("PYTHONPATH", &format!("{old}/usr/share/pyshared/:{now}/usr/share/pyshared/")),
            ("XDG_DATA_DIRS", &format!("/usr/share:{old}/usr/share:{now}/usr/share")),
            ("OWD", &format!("{old}/usr")),
            ("PATH", &format!("{now}/usr/bin/:{old}/usr/bin/:/usr/bin")),
        ]);
        let of = |k: &str| got.iter().find(|(n, _)| n == k).map(|(_, v)| v.clone());
        assert_eq!(of("LD_LIBRARY_PATH"), Some(None), "git no longer loads the old copy's OpenSSL");
        assert_eq!(of("PYTHONPATH"), Some(None));
        assert_eq!(of("OWD"), Some(None));
        assert_eq!(of("XDG_DATA_DIRS"), Some(Some("/usr/share".into())));
        assert_eq!(of("PATH"), Some(Some("/home/me/.local/bin:/usr/bin".into())));
    }

    #[cfg(not(windows))] // Unix PATHs and sh quoting
    #[test]
    fn outside_an_appimage_only_path_changes() {
        let got = env(&[("PYTHONHOME", "/opt/py"), ("PATH", "/usr/bin")]);
        assert_eq!(got, vec![("PATH".to_string(), Some("/home/me/.local/bin:/usr/bin".to_string()))]);
    }

    #[cfg(windows)]
    #[test]
    fn windows_path_is_found_under_its_own_name() {
        // Windows calls it `Path`: missing it left `vision service install` with only ~/.local/bin, for good.
        let got = env(&[("Path", r"C:\Windows\system32;C:\Program Files\Git\cmd")]);
        let path = got.iter().find(|(k, _)| k == "PATH").and_then(|(_, v)| v.clone()).unwrap();
        assert!(path.ends_with(r";C:\Windows\system32;C:\Program Files\Git\cmd"), "{path}");
    }

    #[cfg(windows)]
    #[test]
    fn windows_saved_path_comes_before_what_the_app_inherited() {
        // Started from Git Bash, the app had no System32 or PowerShell: `vision upgrade` couldn't start `powershell`.
        let saved = [r"C:\Windows\system32".to_string(), r"C:\Windows\System32\WindowsPowerShell\v1.0\".to_string()];
        let inherited = [("PATH".to_string(), r"C:\Program Files\Git\usr\bin;C:\Windows\system32".to_string())];
        let got = child_env(inherited.into_iter(), Some(std::path::Path::new(r"C:\Users\me")), &saved);
        let path = got.iter().find(|(k, _)| k == "PATH").and_then(|(_, v)| v.clone()).unwrap();
        assert_eq!(
            path,
            r"C:\Users\me\.local/bin;C:\Windows\system32;C:\Windows\System32\WindowsPowerShell\v1.0\;C:\Program Files\Git\usr\bin"
        );
    }

    #[test]
    fn saved_path_entries_have_their_variables_filled_in() {
        let path = std::env::var("PATH").unwrap(); // a variable set everywhere
        assert_eq!(expand("%PATH%/bin"), format!("{path}/bin"));
        assert_eq!(expand("%NOT_A_VISION_VARIABLE%/bin"), "%NOT_A_VISION_VARIABLE%/bin");
        assert_eq!(expand("50%"), "50%");
        assert_eq!(expand("%%"), "%%");
    }

    #[test]
    fn addresses_are_normalized_like_the_phone_does() {
        assert_eq!(normalize(" studio.example.ts.net/ "), Some("https://studio.example.ts.net".into()));
        assert_eq!(normalize("http://127.0.0.1:8765"), Some("http://127.0.0.1:8765".into()));
        assert_eq!(normalize("  "), None);
    }

    #[cfg(windows)]
    #[test]
    fn powershell_arguments_are_quoted() {
        assert_eq!(quote(r"C:\Users\me\vision.cmd"), r"'C:\Users\me\vision.cmd'");
        assert_eq!(quote("it's"), "'it''s'");
    }

    #[cfg(not(windows))] // Unix PATHs and sh quoting
    #[test]
    fn shell_arguments_are_quoted() {
        assert_eq!(quote("/home/a b/vision"), "'/home/a b/vision'");
        assert_eq!(quote("it's"), "'it'\\''s'");
    }

    #[test]
    fn a_pasted_picture_comes_out_as_a_png() {
        let png = png_of(2, 1, &[255, 0, 0, 255, 0, 0, 255, 128]).unwrap();
        assert_eq!(&png[..8], b"\x89PNG\r\n\x1a\n");
        let mut reader = png::Decoder::new(std::io::Cursor::new(png)).read_info().unwrap();
        let mut px = vec![0; reader.output_buffer_size().unwrap()];
        reader.next_frame(&mut px).unwrap();
        assert_eq!(px, [255, 0, 0, 255, 0, 0, 255, 128]);
    }

    #[test]
    fn upload_names_are_decoded() {
        assert_eq!(percent_decode("my%20photo%C3%A9.png"), "my photoé.png");
        assert_eq!(percent_decode("100%"), "100%");
        assert_eq!(percent_decode("a%2"), "a%2");
    }

    #[test]
    fn a_no_keeps_its_code_and_its_words() {
        assert_eq!(refused(404, &json!({ "detail": "no agent a1" })), json!({ "status": 404, "detail": "no agent a1" }));
        // A proxy's page, or a field that didn't fit: nothing there to read out.
        for data in [Value::Null, json!({ "detail": "" }), json!({ "detail": [{ "msg": "Field required" }] })] {
            assert_eq!(refused(502, &data), json!({ "status": 502, "detail": "HTTP 502" }));
        }
    }

    #[test]
    fn a_merge_is_waited_for_as_long_as_it_may_take() {
        let post = reqwest::Method::POST;
        assert!(answer_wait(&post, "chats/co/agents/a1/merge") > Duration::from_secs(1800));
        for path in ["chats/co/agents/a1/close", "chats/co/agents/a1/tell", "merge/chats"] {
            assert_eq!(answer_wait(&post, path), Duration::from_secs(60), "{path}");
        }
        assert_eq!(answer_wait(&reqwest::Method::GET, "chats/co/agents/a1/merge"), Duration::from_secs(60));
    }

    #[test]
    fn a_saved_list_from_an_older_version_still_loads() {
        let all: Computers = serde_json::from_str(r#"{"current": "https://studio.example", "list": [{"url": "https://studio.example", "token": "k", "name": "Studio"}]}"#).unwrap();
        assert_eq!(all.current().unwrap().machine, "", "which install it is comes with its next greeting");
        let kept = serde_json::to_string(&Computers { list: vec![Pairing { machine: "m1".into(), ..all.list[0].clone() }], ..all }).unwrap();
        assert_eq!(serde_json::from_str::<Computers>(&kept).unwrap().list[0].machine, "m1");
    }

    #[test]
    fn only_addresses_another_computer_can_reach_are_passed_on() {
        let given = [
            "http://127.0.0.1:8765", "http://localhost:8765", "http://[::1]:8765", "http://127.1.2.3", "http://0.0.0.0:8765", "http://app.localhost",
            "", "http://192.168.1.20:8765/", "https://tank.example.ts.net", "http://192.168.1.20:8765", "localhost.example.com",
        ];
        assert_eq!(reachable(given), ["http://192.168.1.20:8765", "https://tank.example.ts.net", "https://localhost.example.com"]);
        assert!(reachable(["http://127.0.0.1:8765", ""]).is_empty());
    }

    /// A Vision that gives these answers, one per connection and in this order, and keeps what it was asked.
    fn vision(answers: Vec<(u16, Value)>) -> (Pairing, std::thread::JoinHandle<Vec<String>>) {
        use std::io::{Read, Write};
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", server.local_addr().unwrap());
        let asked = std::thread::spawn(move || {
            answers
                .into_iter()
                .map(|(code, answer)| {
                    let (mut socket, _) = server.accept().unwrap();
                    let (mut got, mut buf) = (Vec::new(), [0; 4096]);
                    loop {
                        let n = socket.read(&mut buf).unwrap();
                        got.extend_from_slice(&buf[..n]);
                        let text = String::from_utf8_lossy(&got);
                        let Some((head, body)) = text.split_once("\r\n\r\n") else { continue };
                        let length = head.lines().find_map(|l| l.to_lowercase().strip_prefix("content-length:").map(|v| v.trim().parse::<usize>().unwrap()));
                        if n == 0 || body.len() >= length.unwrap_or(0) {
                            break;
                        }
                    }
                    let answer = answer.to_string();
                    write!(socket, "HTTP/1.1 {code} X\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{answer}", answer.len()).unwrap();
                    String::from_utf8(got).unwrap()
                })
                .collect()
        });
        (Pairing { url, token: "key".into(), name: String::new(), machine: String::new() }, asked)
    }

    fn linked(home: &Pairing, other: &Pairing) -> Result<Value, Value> {
        tauri::async_runtime::block_on(link_computers(&reqwest::Client::new(), home, other))
    }

    #[test]
    fn linking_asks_one_computer_where_it_is_and_tells_the_other() {
        let (home, home_asked) = vision(vec![(200, json!({ "computers": [], "added": { "name": "tank", "places": 12 } }))]);
        let (mut other, other_asked) = vision(vec![(200, json!({ "url": "https://tank.example.ts.net", "local": "http://192.168.1.20:8765" }))]);
        other.token = "its key".into();
        other.name = "tank".into();
        assert_eq!(linked(&home, &other).unwrap()["added"]["places"], 12);
        let asked = &other_asked.join().unwrap()[0];
        assert!(asked.starts_with("GET /pairing ") && asked.contains("Bearer its key"), "{asked}");
        let asked = &home_asked.join().unwrap()[0];
        let (head, body) = asked.split_once("\r\n\r\n").unwrap();
        assert!(head.starts_with("POST /conductor/computers ") && head.contains("Bearer key"), "{head}");
        let body: Value = serde_json::from_str(body).unwrap();
        // Not the address it was asked at: 127.0.0.1 is the first computer itself to the first computer.
        assert_eq!(body, json!({ "urls": ["https://tank.example.ts.net", "http://192.168.1.20:8765"], "token": "its key", "name": "tank" }));
    }

    #[test]
    fn linking_passes_a_no_on_and_says_who_gave_no_answer() {
        let here = json!({ "url": "https://tank.example.ts.net", "local": "" });
        let (home, home_asked) = vision(vec![(409, json!({ "detail": "Update Vision on tank first." }))]);
        let (other, _) = vision(vec![(200, here.clone())]);
        assert_eq!(linked(&home, &other).unwrap_err(), json!({ "status": 409, "detail": "Update Vision on tank first." }));
        home_asked.join().unwrap(); // and its door is closed from here on
        let (other, _) = vision(vec![(200, here)]);
        assert_eq!(linked(&home, &other).unwrap_err()["silent"], "home");
        assert_eq!(linked(&other, &home).unwrap_err()["silent"], "other");
        // It listens to its own computer only.
        let (other, _) = vision(vec![(200, json!({ "url": "http://127.0.0.1:8765", "local": "" }))]);
        assert_eq!(linked(&home, &other).unwrap_err()["silent"], "address");
    }

    #[test]
    fn the_tray_only_ever_shows_activity() {
        assert_eq!(tray_action("tray_agents"), Some("activity"));
        assert_eq!(tray_action("tray_new_chat"), Some("new_chat"));
        assert_eq!(tray_action("tray_status"), None);
    }

    #[test]
    fn the_socket_follows_the_scheme() {
        assert_eq!(socket_url("http://127.0.0.1:8765"), "ws://127.0.0.1:8765/ws");
        assert_eq!(socket_url("https://studio.example.ts.net"), "wss://studio.example.ts.net/ws");
    }
}
