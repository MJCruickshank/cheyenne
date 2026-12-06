// Trial of Tauri as the shell of the Cheyenne desktop app.
//
// It does the least that answers the question "does the board work in the system's own web view":
// start the board's server, wait for it, and show the board in a window. No key dialog, no updates.
//
// With CHEYENNE_PROBE=<file> the app measures the map, video support and image export inside the
// web view, writes the result to <file> as JSON and quits.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::webview::{NewWindowResponse, PageLoadEvent};
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder};

const HOST: &str = "127.0.0.1";
/// Not the Electron app's port (48642), so both can be open at once and keep separate settings.
const PORT: u16 = 48652;
const PROBE_JS: &str = include_str!("probe.js");

struct Server(Mutex<Option<Child>>);
struct ProbePort(Option<u16>);

/// The frozen server inside the bundle, or the board's own Python when run from the source tree.
fn server_command(app: &AppHandle) -> Result<Command, String> {
    let exe = if cfg!(windows) { "cheyenne-server.exe" } else { "cheyenne-server" };
    if let Ok(dir) = app.path().resource_dir() {
        let frozen = dir.join("server").join(exe);
        if frozen.exists() && std::env::var_os("CHEYENNE_USE_SOURCE").is_none() {
            return Ok(Command::new(frozen));
        }
    }
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let python = std::env::var_os("CHEYENNE_PYTHON").map(PathBuf::from).unwrap_or_else(|| {
        if cfg!(windows) { repo.join(".venv").join("Scripts").join("python.exe") } else { repo.join(".venv").join("bin").join("python") }
    });
    let entry = repo.join("desktop").join("server_entry.py");
    if !python.exists() || !entry.exists() {
        return Err(format!("no frozen server in the app, and no Python at {}", python.display()));
    }
    let mut command = Command::new(python);
    command.arg(entry);
    Ok(command)
}

fn start_server(app: &AppHandle) -> Result<Child, String> {
    let data = app.path().app_data_dir().map_err(|e| e.to_string())?;
    let logs = data.join("logs");
    std::fs::create_dir_all(&logs).map_err(|e| e.to_string())?;
    let log = std::fs::File::create(logs.join("server.log")).map_err(|e| e.to_string())?;
    let mut command = server_command(app)?;
    command
        .args(["--host", HOST, "--port", &PORT.to_string()])
        .env("CHEYENNE_DESKTOP", "1")
        .env("CHEYENNE_CACHE", data.join("cache"))
        .env("CHEYENNE_STATE", data.join("board"))
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped()) // the server stops when this pipe closes, so it cannot outlive the app
        .stdout(log.try_clone().map_err(|e| e.to_string())?)
        .stderr(log);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    command.spawn().map_err(|e| format!("the server did not start: {e}"))
}

/// True once the server answers `GET /` with 200.
fn server_ready() -> bool {
    let Ok(mut stream) = TcpStream::connect((HOST, PORT)) else { return false };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(3)));
    let request = format!("GET / HTTP/1.0\r\nHost: {HOST}:{PORT}\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut head = [0u8; 16];
    matches!(stream.read(&mut head), Ok(n) if n >= 12 && &head[9..12] == b"200")
}

/// Waits for the probe's one POST, writes its body to `file` and quits the app.
fn receive_probe(listener: TcpListener, file: PathBuf, app: AppHandle) {
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let Ok(mut stream) = stream else { continue };
            let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
            let mut request = Vec::new();
            let mut chunk = [0u8; 8192];
            let mut body_at = None;
            let mut length = 0usize;
            loop {
                match stream.read(&mut chunk) {
                    Ok(0) | Err(_) => break,
                    Ok(n) => request.extend_from_slice(&chunk[..n]),
                }
                if body_at.is_none() {
                    if let Some(i) = request.windows(4).position(|w| w == b"\r\n\r\n") {
                        body_at = Some(i + 4);
                        let head = String::from_utf8_lossy(&request[..i]).to_ascii_lowercase();
                        length = head
                            .lines()
                            .find_map(|l| l.strip_prefix("content-length:").and_then(|v| v.trim().parse().ok()))
                            .unwrap_or(0);
                    }
                }
                if let Some(at) = body_at {
                    if request.len() >= at + length {
                        break;
                    }
                }
            }
            let _ = stream.write_all(b"HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\n\r\n");
            let Some(at) = body_at else { continue };
            if length == 0 || !request.starts_with(b"POST") {
                continue;
            }
            let _ = std::fs::write(&file, &request[at..]);
            app.exit(0);
            return;
        }
    });
}

fn main() {
    let app = tauri::Builder::default()
        .manage(Server(Mutex::new(None)))
        .on_page_load(|webview, payload| {
            let board = format!("http://{HOST}:{PORT}/");
            if payload.event() != PageLoadEvent::Finished || !payload.url().as_str().starts_with(&board) {
                return;
            }
            if let Some(port) = webview.state::<ProbePort>().0 {
                let report = format!("http://{HOST}:{port}/");
                let _ = webview.eval(PROBE_JS.replace("__REPORT_URL__", &report));
            }
        })
        .setup(|app| {
            let handle = app.handle().clone();

            let mut probe_port = None;
            if let Some(file) = std::env::var_os("CHEYENNE_PROBE") {
                let listener = TcpListener::bind((HOST, 0))?;
                probe_port = Some(listener.local_addr()?.port());
                receive_probe(listener, PathBuf::from(file), handle.clone());
            }
            app.manage(ProbePort(probe_port));

            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Cheyenne (Tauri trial)")
                .inner_size(1440.0, 900.0)
                .min_inner_size(360.0, 520.0)
                // window.open: the board opens a camera in a window of its own (cam.html). Its own
                // pages may; anything else is refused (the real app would hand it to the browser).
                .on_new_window(|url, _features| {
                    let board = format!("http://{HOST}:{PORT}/");
                    if url.as_str().starts_with(&board) || url.as_str() == "about:blank" {
                        NewWindowResponse::Allow
                    } else {
                        NewWindowResponse::Deny
                    }
                })
                .build()?;

            match start_server(&handle) {
                Ok(child) => *handle.state::<Server>().0.lock().unwrap() = Some(child),
                Err(message) => {
                    eprintln!("{message}");
                    std::process::exit(1);
                }
            }
            std::thread::spawn(move || {
                let started = Instant::now();
                while !server_ready() {
                    if started.elapsed() > Duration::from_secs(120) {
                        eprintln!("the server did not answer within two minutes");
                        handle.exit(1);
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(250));
                }
                let url = Url::parse(&format!("http://{HOST}:{PORT}/")).unwrap();
                let _ = window.navigate(url);
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the trial app could not start");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut child) = handle.state::<Server>().0.lock().unwrap().take() {
                drop(child.stdin.take()); // the polite way: the server sees its parent go
                std::thread::sleep(Duration::from_millis(300));
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    });
}
