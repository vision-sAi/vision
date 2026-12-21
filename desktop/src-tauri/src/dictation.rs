//! A local pipe only. A paired server cannot start this computer's microphone.
use std::io::{BufRead, BufReader, Write};
use std::process::{ChildStdin, Command, Stdio};
use std::sync::Mutex;
use tauri::{State, ipc::Channel};

#[derive(Default)]
pub struct Session(Mutex<Option<(String, ChildStdin)>>);

#[tauri::command]
pub fn voice_open(
    session: State<'_, Session>,
    id: String,
    events: Channel<String>,
) -> Result<(), String> {
    if !cfg!(windows) {
        return Err("Claude Code dictation requires Windows.".into());
    }
    let home = dirs::home_dir().ok_or("Home folder not found")?;
    let install = home.join(".local/share/vision/app");
    let (python, cwd) = (install.join(".venv/Scripts/python.exe"), install);
    #[cfg(debug_assertions)]
    let (python, cwd) = {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let dev = root.join(".venv-dev/Scripts/python.exe");
        if dev.is_file() {
            (dev, root)
        } else {
            (python, cwd)
        }
    };
    let mut cmd = Command::new(python);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000);
    }
    for (key, value) in super::child_env(std::env::vars(), Some(&home), &super::saved_path()) {
        match value {
            Some(v) => cmd.env(key, v),
            None => cmd.env_remove(key),
        };
    }
    let mut child = cmd
        .current_dir(cwd)
        .args(["-I", "-u", "-m", "vision.desktop_voice"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Couldn't open local Vision: {e}"))?;
    let input = child.stdin.take().ok_or("No input pipe")?;
    let output = child.stdout.take().ok_or("No output pipe")?;
    *session.inner().0.lock().unwrap() = Some((id, input));
    std::thread::spawn(move || {
        for line in BufReader::new(output).lines().map_while(Result::ok) {
            if events.send(line).is_err() {
                let _ = child.kill();
                break;
            }
        }
        let _ = child.wait();
        let _ = events.send(r#"{"type":"closed"}"#.into());
    });
    Ok(())
}

#[tauri::command]
pub fn voice_key(session: State<'_, Session>, id: String, key: String) -> Result<(), String> {
    let mut guard = session.inner().0.lock().unwrap();
    let (current, input) = guard.as_mut().ok_or("Voice session ended")?;
    if current != &id {
        return Err("Voice session changed".into());
    }
    match key.as_str() {
        "close" => {
            guard.take();
            Ok(())
        }
        "start" | "stop" | "up" | "down" | "f2" => {
            writeln!(input, "{key}").map_err(|_| "Claude Code voice disconnected".into())
        }
        _ => Err("Unknown voice control".into()),
    }
}
