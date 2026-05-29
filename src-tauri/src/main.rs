#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod stats;

use std::fs::OpenOptions;
use std::path::PathBuf;
use std::net::{TcpStream, ToSocketAddrs};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

use tauri::Manager;
use tauri::{PhysicalPosition, PhysicalSize, Size};

struct BackendProcess(Mutex<Option<Child>>);

fn is_backend_port_open() -> bool {
    let Ok(mut addresses) = ("127.0.0.1", 8765).to_socket_addrs() else {
        return false;
    };
    let Some(address) = addresses.next() else {
        return false;
    };
    TcpStream::connect_timeout(&address, Duration::from_millis(250)).is_ok()
}

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x08000000;

#[cfg(target_os = "windows")]
fn hide_child_console(command: &mut Command) {
    use std::os::windows::process::CommandExt;

    command.creation_flags(CREATE_NO_WINDOW);
}

#[cfg(not(target_os = "windows"))]
fn hide_child_console(_command: &mut Command) {}

fn start_backend(app: &tauri::App) -> tauri::Result<Child> {
    let resource_dir = app.path().resource_dir()?;
    let bundled_backend_path = resource_dir.join("backend").join("tg-fusion-backend.exe");
    let bundled_sing_box_path = resource_dir
        .join("bin")
        .join("sing-box")
        .join("windows-x64")
        .join("sing-box.exe");
    let project_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap_or_else(|| std::path::Path::new("."));
    let dev_python_path = project_dir
        .join("backend")
        .join(".venv")
        .join("Scripts")
        .join("python.exe");
    let dev_backend_script = project_dir.join("backend").join("run_backend.py");
    let dev_sing_box_path = project_dir
        .join("bin")
        .join("sing-box")
        .join("windows-x64")
        .join("sing-box.exe");
    let data_dir = app.path().app_data_dir()?;
    let log_path = data_dir.join("backend.log");

    std::fs::create_dir_all(&data_dir)?;
    let stdout = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)?;
    let stderr = stdout.try_clone()?;

    let mut command = if bundled_backend_path.exists() {
        let mut command = Command::new(bundled_backend_path);
        command
            .arg("8765")
            .env("TG_FUSION_SING_BOX_PATH", bundled_sing_box_path)
            .current_dir(resource_dir);
        command
    } else {
        let mut command = Command::new(dev_python_path);
        command
            .arg(dev_backend_script)
            .arg("8765")
            .env("TG_FUSION_SING_BOX_PATH", dev_sing_box_path)
            .current_dir(project_dir);
        command
    };
    command
        .env("TG_AI_APP_VERSION", env!("CARGO_PKG_VERSION"))
        .env("TG_FUSION_DATA_DIR", &data_dir)
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(stderr));
    hide_child_console(&mut command);
    Ok(command.spawn()?)
}

fn stop_backend(app: &tauri::AppHandle) {
    let resource_dir = app.path().resource_dir().ok();
    let bundled_backend_exists = resource_dir
        .as_ref()
        .map(|dir| dir.join("backend").join("tg-fusion-backend.exe").exists())
        .unwrap_or(false);

    let Some(state) = app.try_state::<BackendProcess>() else {
        #[cfg(target_os = "windows")]
        if bundled_backend_exists {
            let _ = Command::new("taskkill")
                .args(["/IM", "tg-fusion-backend.exe", "/T", "/F"])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .creation_flags(CREATE_NO_WINDOW)
                .status();
            std::thread::sleep(Duration::from_millis(1200));
        }
        return;
    };
    let Ok(mut backend) = state.0.lock() else {
        return;
    };
    let Some(mut child) = backend.take() else {
        #[cfg(target_os = "windows")]
        if bundled_backend_exists {
            let _ = Command::new("taskkill")
                .args(["/IM", "tg-fusion-backend.exe", "/T", "/F"])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .creation_flags(CREATE_NO_WINDOW)
                .status();
            std::thread::sleep(Duration::from_millis(1200));
        }
        return;
    };

    let pid = child.id();
    #[cfg(target_os = "windows")]
    {
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .status();
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = child.kill();
    }
    let _ = child.wait();
    std::thread::sleep(Duration::from_millis(1200));
}

#[tauri::command]
fn stop_backend_process(app: tauri::AppHandle) {
    stop_backend(&app);
}

#[tauri::command]
fn write_json_file(path: PathBuf, content: String) -> Result<(), String> {
    std::fs::write(path, content).map_err(|error| error.to_string())
}

fn resize_main_window(app: &tauri::AppHandle) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let Ok(Some(monitor)) = window.current_monitor() else {
        return;
    };
    let size = monitor.size();
    let width = ((size.width as f64) * 0.95).round().max(1200.0) as u32;
    let height = ((size.height as f64) * 0.9).round().max(800.0) as u32;
    let _ = window.set_size(Size::Physical(PhysicalSize { width, height }));
    let pos_x = ((size.width.saturating_sub(width)) / 2) as i32;
    let pos_y = ((size.height.saturating_sub(height)) / 2) as i32;
    let _ = window.set_position(PhysicalPosition { x: pos_x, y: pos_y });
    let _ = window.show();
}

fn focus_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn main() {
    let app = tauri::Builder::default()
        // 单实例锁：防止本机同时打开两个客户端抢同一个本地数据库 / Telegram session / 代理端口。
        // 第二个实例启动时会把命令行参数发给第一个实例的回调，这里只把已有窗口拉到前台。
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            focus_main_window(app);
        }))
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![stop_backend_process, write_json_file])
        .setup(|app| {
            let backend = if is_backend_port_open() {
                None
            } else {
                Some(start_backend(app)?)
            };
            app.manage(BackendProcess(Mutex::new(backend)));
            resize_main_window(&app.handle());

            // 匿名安装/活跃统计上报，错误全部静默
            let was_new = match stats::ensure_install_id(&app.handle()) {
                Some((_, was_new)) => was_new,
                None => false,
            };
            stats::spawn_report(app.handle().clone(), was_new);

            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } = event {
                stop_backend(&window.app_handle());
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if matches!(event, tauri::RunEvent::ExitRequested { .. } | tauri::RunEvent::Exit) {
            stop_backend(app_handle);
        }
    });
}
