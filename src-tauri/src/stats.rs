use std::path::PathBuf;
use std::time::Duration;

use serde_json::json;
use tauri::Manager;

const REPORT_ENDPOINT: &str = "https://stats.aihop.org/api/report";
const INSTALL_ID_FILE: &str = "install_id";

/// 返回 (install_id, was_new)。was_new = true 表示这是新生成的 ID（首次安装）。
/// 任何错误都会被吞掉并返回 None，绝不影响主流程。
pub fn ensure_install_id(app: &tauri::AppHandle) -> Option<(String, bool)> {
    let dir = app.path().app_data_dir().ok()?;
    if let Err(err) = std::fs::create_dir_all(&dir) {
        eprintln!("stats: create app_data_dir failed: {err}");
        return None;
    }
    let path: PathBuf = dir.join(INSTALL_ID_FILE);
    if let Ok(content) = std::fs::read_to_string(&path) {
        let trimmed = content.trim();
        if is_valid_install_id(trimmed) {
            return Some((trimmed.to_string(), false));
        }
    }
    let id = uuid::Uuid::new_v4().to_string();
    if let Err(err) = std::fs::write(&path, &id) {
        eprintln!("stats: write install_id failed: {err}");
        return None;
    }
    Some((id, true))
}

fn is_valid_install_id(value: &str) -> bool {
    let len = value.len();
    if !(8..=64).contains(&len) {
        return false;
    }
    value
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-')
}

/// 异步发起一次匿名上报。错误全部静默。
pub fn spawn_report(app: tauri::AppHandle, was_new: bool) {
    let Some((install_id, _)) = ensure_install_id(&app) else {
        return;
    };
    let event = if was_new { "install" } else { "launch" };
    let app_version = env!("CARGO_PKG_VERSION").to_string();
    let os_version = os_info::get().version().to_string();
    let locale = sys_locale::get_locale().unwrap_or_else(|| "unknown".to_string());

    tauri::async_runtime::spawn(async move {
        let body = json!({
            "install_id": install_id,
            "app_version": app_version,
            "os": "windows",
            "os_version": os_version,
            "locale": locale,
            "event": event,
        });

        let client = match reqwest::Client::builder()
            .timeout(Duration::from_secs(5))
            .user_agent(format!("xinghe-engine/{}", env!("CARGO_PKG_VERSION")))
            .build()
        {
            Ok(c) => c,
            Err(err) => {
                eprintln!("stats: build client failed: {err}");
                return;
            }
        };

        match client.post(REPORT_ENDPOINT).json(&body).send().await {
            Ok(resp) => {
                if !resp.status().is_success() {
                    eprintln!("stats: report responded {}", resp.status());
                }
            }
            Err(err) => {
                eprintln!("stats: report failed: {err}");
            }
        }
    });
}
