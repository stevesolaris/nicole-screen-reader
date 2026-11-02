use serde::{Deserialize, Serialize};
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::{
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::Mutex,
};
use tauri::Manager;

struct WorkerState(Mutex<Option<Child>>);

#[derive(Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct ReaderSettings {
    display: u32,
    left: i32,
    top: i32,
    width: u32,
    height: u32,
    speaker_mode: String,
    split_percent: u32,
    excluded_talker: String,
    remove_markdown_italics: bool,
    remove_italic_lines: bool,
    keep_quoted_only: bool,
    remove_brackets: bool,
    interval_ms: u64,
    voice: String,
    language: String,
    audio_device: String,
    tesseract_path: String,
    text_source: String,
}

/// Development builds run the checkout's script with its venv so edits apply at
/// once. Release builds only use the frozen worker shipped in the resources, so
/// they never depend on Python, Tesseract or Kokoro being installed on the PC.
fn worker_command(app: &tauri::AppHandle) -> Result<Command, String> {
    if cfg!(debug_assertions) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..");
        let venv = root.join(".venv/Scripts/python.exe");
        let python = if venv.exists() { venv } else { PathBuf::from("python") };
        let mut command = Command::new(python);
        command.arg(root.join("worker/reader_worker.py"));
        return Ok(command);
    }
    let exe = app
        .path()
        .resource_dir()
        .map_err(|e| e.to_string())?
        .join("worker/reader_worker.exe");
    if !exe.exists() {
        return Err(format!(
            "Nicole's reader engine is missing ({}). Please reinstall Nicole Screen Reader.",
            exe.display()
        ));
    }
    Ok(Command::new(exe))
}

fn run_worker(app: &tauri::AppHandle, args: &[&str]) -> Result<String, String> {
    let mut command = worker_command(app)?;
    command.args(args).env("PYTHONUTF8", "1");
    #[cfg(windows)]
    command.creation_flags(0x08000000);
    let output = command
        .output()
        .map_err(|e| format!("Python worker could not start: {e}"))?;
    if output.status.success() {
        Ok(String::from_utf8_lossy(&output.stdout).into_owned())
    } else {
        Err(String::from_utf8_lossy(&output.stderr).to_string())
    }
}

#[tauri::command]
fn probe_worker(app: tauri::AppHandle) -> Result<serde_json::Value, String> {
    let mut value: serde_json::Value =
        serde_json::from_str(&run_worker(&app, &["--probe"])?).map_err(|e| e.to_string())?;
    let displays: Vec<_> = app.available_monitors().map_err(|e| e.to_string())?.into_iter().map(|m| {
        serde_json::json!({"left": m.position().x, "top": m.position().y, "width": m.size().width, "height": m.size().height, "scaleFactor": m.scale_factor()})
    }).collect();
    value["displays"] = serde_json::json!(displays);
    Ok(value)
}

#[tauri::command]
fn preview_display(app: tauri::AppHandle, display: usize) -> Result<serde_json::Value, String> {
    serde_json::from_str(&run_worker(&app, &["--preview", &display.to_string()])?)
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn test_capture(app: tauri::AppHandle, settings: ReaderSettings) -> Result<String, String> {
    let json = serde_json::to_string(&settings).map_err(|e| e.to_string())?;
    run_worker(&app, &["--once", &json])
}

#[tauri::command]
fn start_reader(
    app: tauri::AppHandle,
    state: tauri::State<WorkerState>,
    settings: ReaderSettings,
) -> Result<String, String> {
    let mut guard = state.0.lock().map_err(|e| e.to_string())?;
    if guard.is_some() {
        return Err("Reader is already running".into());
    }
    let json = serde_json::to_string(&settings).map_err(|e| e.to_string())?;
    let mut command = worker_command(&app)?;
    command
        .arg("--run")
        .arg(json)
        .arg("--parent-pid")
        .arg(std::process::id().to_string())
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    #[cfg(windows)]
    command.creation_flags(0x08000000);
    let mut child = command.spawn().map_err(|e| e.to_string())?;
    let stdout = child
        .stdout
        .take()
        .ok_or("Worker readiness pipe was unavailable")?;
    let mut reader = BufReader::new(stdout);
    let mut line = String::new();
    let mut startup_state = "Nicole is listening.".to_string();
    let ready = loop {
        line.clear();
        let read = reader
            .read_line(&mut line)
            .map_err(|error| error.to_string())?;
        if read == 0 {
            break false;
        }
        if line.trim() == "NICOLE_READY" {
            break true;
        }
        if line.trim() == "NICOLE_NATIVE_EMPTY" {
            startup_state = "Native mode is listening, but no accessible text is currently exposed inside the capture area.".to_string();
        }
    };
    if !ready {
        let _ = child.kill();
        return Err("Reader stopped before its baseline and voice were ready".into());
    }
    *guard = Some(child);
    Ok(startup_state)
}

#[tauri::command]
fn stop_reader(state: tauri::State<WorkerState>) -> Result<(), String> {
    let mut guard = state.0.lock().map_err(|e| e.to_string())?;
    if let Some(mut child) = guard.take() {
        child.kill().map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(WorkerState(Mutex::new(None)))
        .on_window_event(|window, event| {
            if window.label() == "main" && matches!(event, tauri::WindowEvent::Destroyed) {
                if let Ok(mut worker) = window.state::<WorkerState>().0.lock() {
                    if let Some(mut child) = worker.take() {
                        let _ = child.kill();
                    }
                }
                window.app_handle().exit(0);
            }
        })
        .invoke_handler(tauri::generate_handler![
            probe_worker,
            preview_display,
            test_capture,
            start_reader,
            stop_reader
        ])
        .run(tauri::generate_context!())
        .expect("error while running Nicole Screen Reader");
}
