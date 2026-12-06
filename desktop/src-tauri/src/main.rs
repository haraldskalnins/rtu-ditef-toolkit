#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::io::Write;
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Manager, State};

type AppResult<T> = Result<T, String>;

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct Project {
    path: PathBuf,
    yaml: String,
    bib_path: String,
    bib: String,
}

struct Session {
    project: Project,
    bib_exists: bool,
    workspace: Arc<tempfile::TempDir>,
    preview: Option<(u64, Vec<u8>)>,
    export: Option<u64>,
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct Toolchain {
    python: Option<PathBuf>,
    tex_bin: Option<PathBuf>,
}

#[derive(Default)]
struct AppState {
    session: Mutex<Option<Session>>,
    tools: Mutex<Toolchain>,
    build: Mutex<()>,
}

fn error(e: impl std::fmt::Display) -> String {
    e.to_string()
}

fn engine_root(app: &AppHandle) -> AppResult<PathBuf> {
    let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    if cfg!(debug_assertions) && source.join("rtu_desktop.py").is_file() {
        return source.canonicalize().map_err(error);
    }
    app.path()
        .resource_dir()
        .map(|dir| dir.join("engine"))
        .map_err(error)
}

fn tool_path(tools: &Toolchain) -> AppResult<std::ffi::OsString> {
    let mut paths: Vec<_> = tools.tex_bin.iter().cloned().collect();
    if cfg!(target_os = "macos") {
        paths.extend(
            ["/Library/TeX/texbin", "/opt/homebrew/bin", "/usr/local/bin"].map(PathBuf::from),
        );
    }
    paths.extend(std::env::split_paths(
        &std::env::var_os("PATH").unwrap_or_default(),
    ));
    std::env::join_paths(paths).map_err(error)
}

fn python(root: &Path, tools: &Toolchain) -> AppResult<Command> {
    let local = root.join(if cfg!(windows) {
        ".venv/Scripts/python.exe"
    } else {
        ".venv/bin/python"
    });
    let path = tool_path(tools)?;
    let executable = tools
        .python
        .clone()
        .or_else(|| local.is_file().then_some(local))
        .or_else(|| which::which_in("python3", Some(&path), root).ok())
        .or_else(|| which::which_in("python", Some(&path), root).ok())
        .ok_or("Python is missing. Install Python and select its executable in Setup.")?;
    let mut command = Command::new(executable);
    command
        .env("PATH", path)
        .env("PYTHONUTF8", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1");
    Ok(command)
}

fn engine(root: &Path, tools: &Toolchain, request: Value) -> AppResult<Value> {
    let mut child = python(root, tools)?
        .arg(root.join("rtu_desktop.py"))
        .env("RTU_DESKTOP_PARENT", std::process::id().to_string())
        .current_dir(root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(error)?;
    let write = child
        .stdin
        .take()
        .ok_or("Python stdin unavailable")
        .and_then(|mut input| {
            input
                .write_all(request.to_string().as_bytes())
                .map_err(|_| "Could not send request to Python")
        });
    let output = child.wait_with_output().map_err(error)?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).trim().to_owned());
    }
    write?;
    serde_json::from_slice(&output.stdout).map_err(error)
}

fn relative_file(root: &Path, name: &str) -> AppResult<PathBuf> {
    let relative = Path::new(name);
    if name.contains('\\')
        || relative.components().next().is_none()
        || relative
            .components()
            .any(|part| !matches!(part, Component::Normal(_)))
    {
        return Err(format!("Use a project-relative file path: {name}"));
    }
    let mut target = root.to_path_buf();
    for component in relative.components() {
        target.push(component);
        if fs::symlink_metadata(&target).is_ok_and(|info| info.is_symlink()) {
            return Err(format!(
                "Symbolic links are unsupported for project files: {name}"
            ));
        }
    }
    Ok(target)
}

fn parent(path: &Path) -> AppResult<&Path> {
    path.parent()
        .ok_or_else(|| "Choose a file inside a project folder".into())
}

fn read_optional(path: &Path) -> AppResult<Option<String>> {
    match fs::read_to_string(path) {
        Ok(content) => Ok(Some(content)),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(error(err)),
    }
}

fn atomic_write(path: &Path, bytes: &[u8], replace: bool) -> AppResult<()> {
    let dir = parent(path)?;
    let mut file = tempfile::NamedTempFile::new_in(dir).map_err(error)?;
    file.write_all(bytes).map_err(error)?;
    file.as_file().sync_all().map_err(error)?;
    if replace {
        file.persist(path).map_err(error)?;
    } else {
        file.persist_noclobber(path).map_err(error)?;
    }
    Ok(())
}

#[tauri::command]
fn open_project(app: AppHandle, state: State<'_, AppState>, path: PathBuf) -> AppResult<Project> {
    let path = path.canonicalize().map_err(error)?;
    let yaml = fs::read_to_string(&path).map_err(error)?;
    let root = engine_root(&app)?;
    let tools = state.tools.lock().map_err(error)?.clone();
    let result = engine(
        &root,
        &tools,
        json!({"mode":"inspect", "path":path, "yaml":yaml}),
    );
    let name = result
        .ok()
        .and_then(|value| value["bibPath"].as_str().map(str::to_owned))
        .unwrap_or_else(|| "refs.bib".to_owned());
    let bib_file = relative_file(parent(&path)?, &name)?;
    if bib_file == path {
        return Err("The bibliography and thesis must be separate files".into());
    }
    let bib = read_optional(&bib_file)?;
    let bib_exists = bib.is_some();
    let project = Project {
        path,
        yaml,
        bib_path: name,
        bib: bib.unwrap_or_default(),
    };
    let workspace = Arc::new(tempfile::tempdir().map_err(error)?);
    *state.session.lock().map_err(error)? = Some(Session {
        project: project.clone(),
        bib_exists,
        workspace,
        preview: None,
        export: None,
    });
    Ok(project)
}

#[tauri::command]
fn create_project(app: AppHandle, state: State<'_, AppState>, path: PathBuf) -> AppResult<Project> {
    for entry in fs::read_dir(&path).map_err(error)? {
        entry.map_err(error)?;
        return Err("Choose an empty directory for the new thesis".into());
    }
    let root = engine_root(&app)?;
    fs::create_dir(path.join("figures")).map_err(error)?;
    for name in ["refs.bib", "figures/temperature_drop.png", "thesis.yaml"] {
        atomic_write(
            &path.join(name),
            &fs::read(root.join(name)).map_err(error)?,
            false,
        )?;
    }
    open_project(app, state, path.join("thesis.yaml"))
}

#[tauri::command]
fn save_project(
    app: AppHandle,
    state: State<'_, AppState>,
    yaml: String,
    bib: String,
    replace: Option<bool>,
) -> AppResult<Project> {
    let root = engine_root(&app)?;
    let tools = state.tools.lock().map_err(error)?.clone();
    let mut session = state.session.lock().map_err(error)?;
    let session = session.as_mut().ok_or("Open a project first")?;
    let project = &mut session.project;
    let folder = parent(&project.path)?;
    let current_bib = relative_file(folder, &project.bib_path)?;
    let next_name = engine(
        &root,
        &tools,
        json!({"mode":"inspect", "path":project.path, "yaml":yaml}),
    )
    .ok()
    .and_then(|value| value["bibPath"].as_str().map(str::to_owned))
    .unwrap_or_else(|| project.bib_path.clone());
    let next_bib = relative_file(folder, &next_name)?;
    if next_bib == project.path {
        return Err("The bibliography and thesis must be separate files".into());
    }
    if next_name != project.bib_path && bib != project.bib {
        return Err("Save the bibliography edits before changing meta.bibliography".into());
    }
    if !replace.unwrap_or(false)
        && (read_optional(&project.path)?.as_ref() != Some(&project.yaml)
            || read_optional(&current_bib)? != session.bib_exists.then(|| project.bib.clone()))
    {
        return Err("EXTERNAL_CHANGE: project files changed on disk".into());
    }
    let next_content = if next_name != project.bib_path {
        read_optional(&next_bib)?
    } else {
        None
    };
    if bib != project.bib
        || (replace.unwrap_or(false) && next_name == project.bib_path && session.bib_exists)
    {
        fs::create_dir_all(parent(&current_bib)?).map_err(error)?;
        atomic_write(&current_bib, bib.as_bytes(), true)?;
        project.bib = bib;
        session.bib_exists = true;
    }
    if yaml != project.yaml || replace.unwrap_or(false) {
        atomic_write(&project.path, yaml.as_bytes(), true)?;
        project.yaml = yaml;
    }
    if next_name != project.bib_path {
        project.bib_path = next_name;
        session.bib_exists = next_content.is_some();
        project.bib = next_content.unwrap_or_default();
    }
    session.export = None;
    Ok(project.clone())
}

#[tauri::command]
fn set_toolchain(
    app: AppHandle,
    state: State<'_, AppState>,
    python: Option<PathBuf>,
    tex_bin: Option<PathBuf>,
) -> AppResult<()> {
    if python
        .as_ref()
        .is_some_and(|p| !p.is_absolute() || !p.is_file())
        || tex_bin
            .as_ref()
            .is_some_and(|p| !p.is_absolute() || !p.is_dir())
    {
        return Err("Choose an existing Python executable and TeX binaries folder".into());
    }
    let tools = Toolchain { python, tex_bin };
    let config = app.path().app_config_dir().map_err(error)?;
    fs::create_dir_all(&config).map_err(error)?;
    atomic_write(
        &config.join("toolchain.json"),
        &serde_json::to_vec(&tools).map_err(error)?,
        true,
    )?;
    *state.tools.lock().map_err(error)? = tools;
    Ok(())
}

#[tauri::command]
async fn check_toolchain(app: AppHandle) -> AppResult<Vec<Value>> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let tools = state.tools.lock().map_err(error)?.clone();
        let root = engine_root(&app)?;
        let path = tool_path(&tools)?;
        let checks = [
            ("Python 3.10+", "import sys; assert sys.version_info >= (3, 10); print(sys.executable)"),
            ("Python packages", "import yaml, jinja2, pypdf, jsonschema; print('PyYAML, Jinja2, pypdf, jsonschema')"),
        ];
        let mut results = Vec::new();
        for (name, code) in checks {
            let result = python(&root, &tools).and_then(|mut command| command.args(["-c", code]).output().map_err(error));
            let (ok, message) = match result {
                Ok(output) if output.status.success() => (true, String::from_utf8_lossy(&output.stdout).trim().to_owned()),
                Ok(output) => (false, String::from_utf8_lossy(&output.stderr).trim().to_owned()),
                Err(err) => (false, err),
            };
            results.push(json!({"name":name, "ok":ok, "message":message}));
        }
        for name in ["xelatex", "latexmk", "biber"] {
            let found = which::which_in(name, Some(&path), &root).ok();
            results.push(json!({"name":name, "ok":found.is_some(),
                "message":found.map(|p| p.display().to_string()).unwrap_or_else(|| format!("{name} was not found"))}));
        }
        for name in ["fontspec.sty", "biblatex.sty", "iso-authoryear.bbx", "tikz.sty"] {
            let found = which::which_in("kpsewhich", Some(&path), &root).ok()
                .and_then(|tool| Command::new(tool).env("PATH", &path).arg(name).output().ok())
                .filter(|output| output.status.success());
            results.push(json!({"name":name, "ok":found.is_some(),
                "message":found.map(|output| String::from_utf8_lossy(&output.stdout).trim().to_owned())
                    .unwrap_or_else(|| format!("{name} was not found by kpsewhich"))}));
        }
        Ok(results)
    }).await.map_err(error)?
}

#[tauri::command]
async fn run_engine(
    app: AppHandle,
    revision: u64,
    yaml: String,
    bib: String,
    mode: String,
    trusted: Option<bool>,
    package_ortus: Option<bool>,
) -> AppResult<Value> {
    if !matches!(mode.as_str(), "validate" | "preview" | "export") {
        return Err("Unknown engine operation".into());
    }
    if mode != "validate" && !trusted.unwrap_or(false) {
        return Err("Trust this project before compiling TeX".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        // Keep the project workspace alive while also allowing project switches.
        let (project, workspace) = {
            let session = state.session.lock().map_err(error)?;
            let session = session.as_ref().ok_or("Open a project first")?;
            (session.project.clone(), Arc::clone(&session.workspace))
        };
        let build_guard = if mode == "validate" { None } else { Some(state.build.lock().map_err(error)?) };
        let root = engine_root(&app)?;
        let tools = state.tools.lock().map_err(error)?.clone();
        if mode == "export" {
            let mut session = state.session.lock().map_err(error)?;
            let active = session.as_mut().filter(|s| Arc::ptr_eq(&s.workspace, &workspace)).ok_or("Project changed before export")?;
            active.export = None;
        }
        if mode == "export" && (yaml != project.yaml || bib != project.bib) {
            return Err("Save the thesis and bibliography before exporting".into());
        }
        let stage = workspace.path().join(if mode == "export" { "export" } else { "preview" });
        let mut result = engine(&root, &tools, json!({
            "mode":mode, "path":project.path, "workspace":stage, "yaml":yaml, "bib":bib, "bibPath":project.bib_path, "packageOrtus":package_ortus.unwrap_or(false),
        }))?;
        result["revision"] = json!(revision);
        if result["pdf"] == true {
            let mut session = state.session.lock().map_err(error)?;
            let session = session.as_mut().filter(|s| Arc::ptr_eq(&s.workspace, &workspace))
                .ok_or("Project changed while the engine was running")?;
            if mode == "preview" {
                let bytes = fs::read(stage.join("build/thesis.pdf")).map_err(error)?;
                session.preview = Some((revision, bytes));
            } else if mode == "export" {
                session.export = Some(revision);
            }
        }
        drop(build_guard);
        Ok(result)
    }).await.map_err(error)?
}

#[tauri::command]
fn read_pdf(state: State<'_, AppState>, revision: u64) -> AppResult<tauri::ipc::Response> {
    let session = state.session.lock().map_err(error)?;
    let (_, bytes) = session
        .as_ref()
        .and_then(|s| s.preview.as_ref())
        .filter(|(id, _)| *id == revision)
        .ok_or("Preview is unavailable")?;
    Ok(tauri::ipc::Response::new(bytes.clone()))
}

#[tauri::command]
fn export_files(
    state: State<'_, AppState>,
    destination: PathBuf,
    package_ortus: bool,
    revision: u64,
    replace: Option<bool>,
) -> AppResult<()> {
    let session = state.session.lock().map_err(error)?;
    let session = session
        .as_ref()
        .filter(|s| s.export == Some(revision))
        .ok_or("Build this revision before exporting")?;
    let build = session.workspace.path().join("export/build");
    let files = if package_ortus {
        fs::read_dir(build.join("ortus"))
            .map_err(error)?
            .map(|entry| {
                let entry = entry.map_err(error)?;
                Ok((entry.path(), destination.join(entry.file_name())))
            })
            .collect::<AppResult<Vec<_>>>()?
    } else {
        vec![(build.join("thesis.pdf"), destination)]
    };
    let replace = replace.unwrap_or(false);
    if !replace && files.iter().any(|(_, target)| target.exists()) {
        return Err("DESTINATION_EXISTS: export files already exist".into());
    }
    for (source, target) in files {
        atomic_write(&target, &fs::read(source).map_err(error)?, replace)?;
    }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState::default())
        .setup(|app| {
            if let Ok(config) = app.path().app_config_dir() {
                if let Ok(bytes) = fs::read(config.join("toolchain.json")) {
                    if let Ok(tools) = serde_json::from_slice(&bytes) {
                        *app.state::<AppState>()
                            .tools
                            .lock()
                            .expect("toolchain lock") = tools;
                    }
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            open_project,
            create_project,
            save_project,
            set_toolchain,
            check_toolchain,
            run_engine,
            read_pdf,
            export_files
        ])
        .run(tauri::generate_context!())
        .expect("start RTU Thesis Editor");
}
