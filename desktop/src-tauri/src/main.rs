#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Component, Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Manager, State};

type AppResult<T> = Result<T, String>;

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct Project {
    session_id: u64,
    path: PathBuf,
    yaml: String,
    bib_path: String,
    bib: String,
}

struct Session {
    project: Project,
    bib_exists: bool,
    bibliography_resolved: bool,
    saved_version: u64,
    workspace: Arc<tempfile::TempDir>,
    preview: Option<(u64, Vec<u8>)>,
    export: Option<(u64, bool)>,
    typst_worker: Arc<Mutex<Option<TypstWorker>>>,
}

#[derive(Clone, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
struct Toolchain {
    python: Option<PathBuf>,
    tex_bin: Option<PathBuf>,
}

struct TypstWorker {
    child: Child,
    input: Option<ChildStdin>,
    output: BufReader<ChildStdout>,
    tools: Toolchain,
}

impl Drop for TypstWorker {
    fn drop(&mut self) {
        self.input.take();
        let _ = self.child.wait();
    }
}

impl TypstWorker {
    fn start(root: &Path, tools: &Toolchain) -> AppResult<Self> {
        let mut child = python(root, tools)?
            .arg(root.join("thesis_desktop.py"))
            .arg("--watch-server")
            .current_dir(root)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn().map_err(error)?;
        let input = child.stdin.take();
        let output = BufReader::new(child.stdout.take().ok_or("Typst worker output unavailable")?);
        Ok(Self { child, input, output, tools: tools.clone() })
    }

    fn run(&mut self, request: &Value) -> AppResult<Value> {
        let input = self.input.as_mut().ok_or("Typst worker input unavailable")?;
        serde_json::to_writer(&mut *input, request).map_err(error)?;
        input.write_all(b"\n").map_err(error)?;
        input.flush().map_err(error)?;
        let mut response = String::new();
        if self.output.read_line(&mut response).map_err(error)? == 0 {
            return Err("Typst worker stopped unexpectedly".into());
        }
        serde_json::from_str(&response).map_err(error)
    }
}

#[derive(Default)]
struct AppState {
    next_session: AtomicU64,
    resources: Mutex<Option<tempfile::TempDir>>,
    session: Mutex<Option<Session>>,
    tools: Mutex<Toolchain>,
    build: Mutex<()>,
}

fn error(e: impl std::fmt::Display) -> String {
    e.to_string()
}

fn engine_root(app: &AppHandle) -> AppResult<PathBuf> {
    let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    if cfg!(debug_assertions) && source.join("thesis_desktop.py").is_file() {
        return source.canonicalize().map_err(error);
    }
    let state = app.state::<AppState>();
    let mut resources = state.resources.lock().map_err(error)?;
    if resources.is_none() {
        *resources = Some(unpack_engine()?);
    }
    Ok(resources
        .as_ref()
        .expect("unpacked engine")
        .path()
        .to_path_buf())
}

fn unpack_engine() -> AppResult<tempfile::TempDir> {
    let files: &[(&str, &[u8])] = &[
        (
            "thesis_desktop.py",
            include_bytes!("../../../thesis_desktop.py"),
        ),
        (
            "thesis_build.py",
            include_bytes!("../../../thesis_build.py"),
        ),
        (
            "universities/__init__.py",
            include_bytes!("../../../universities/__init__.py"),
        ),
        (
            "universities/active.py",
            include_bytes!("../../../universities/active.py"),
        ),
        (
            "universities/rtu_ditef/__init__.py",
            include_bytes!("../../../universities/rtu_ditef/__init__.py"),
        ),
        (
            "universities/rtu_ditef/renderer.py",
            include_bytes!("../../../universities/rtu_ditef/renderer.py"),
        ),
        (
            "universities/rtu_ditef/build.py",
            include_bytes!("../../../universities/rtu_ditef/build.py"),
        ),
        (
            "universities/rtu_ditef/validator.py",
            include_bytes!("../../../universities/rtu_ditef/validator.py"),
        ),
        ("thesis_text.py", include_bytes!("../../../thesis_text.py")),
        ("thesis_typst.py", include_bytes!("../../../thesis_typst.py")),
        ("thesis_yaml.py", include_bytes!("../../../thesis_yaml.py")),
        (
            "universities/rtu_ditef/thesis.schema.json",
            include_bytes!("../../../universities/rtu_ditef/thesis.schema.json"),
        ),
        (
            "universities/rtu_ditef/rtu.cls",
            include_bytes!("../../../universities/rtu_ditef/rtu.cls"),
        ),
        (
            "universities/rtu_ditef/drawing_frame.tex",
            include_bytes!("../../../universities/rtu_ditef/drawing_frame.tex"),
        ),
        (
            "universities/rtu_ditef/templates/main.tex.j2",
            include_bytes!("../../../universities/rtu_ditef/templates/main.tex.j2"),
        ),
    ];
    let root = tempfile::Builder::new()
        .prefix("rtu-engine-")
        .tempdir()
        .map_err(error)?;
    for (name, bytes) in files {
        let path = root.path().join(name);
        fs::create_dir_all(parent(&path)?).map_err(error)?;
        fs::write(&path, bytes).map_err(error)?;
    }
    Ok(root)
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

fn tool_command(executable: impl AsRef<std::ffi::OsStr>) -> Command {
    let command = Command::new(executable);
    #[cfg(windows)]
    let command = {
        use std::os::windows::process::CommandExt;

        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let mut command = command;
        command.creation_flags(CREATE_NO_WINDOW);
        command
    };
    command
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
        .or_else(|| {
            let names = if cfg!(windows) {
                ["python", "python3"]
            } else {
                ["python3", "python"]
            };
            names
                .into_iter()
                .find_map(|name| which::which_in(name, Some(&path), root).ok())
        })
        .ok_or("Python is missing. Install Python and select its executable in Setup.")?;
    let mut command = tool_command(executable);
    command
        .env("PATH", path)
        .env("PYTHONUTF8", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1");
    Ok(command)
}

fn engine(root: &Path, tools: &Toolchain, request: Value) -> AppResult<Value> {
    let mut child = python(root, tools)?
        .arg(root.join("thesis_desktop.py"))
        .env("THESIS_DESKTOP_PARENT", std::process::id().to_string())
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
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.is_file() => fs::read_to_string(path).map(Some).map_err(error),
        Ok(_) => Err(format!("Choose a regular file: {}", path.display())),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(error(err)),
    }
}

fn prepare_write(path: &Path, bytes: &[u8]) -> AppResult<tempfile::NamedTempFile> {
    let dir = parent(path)?;
    let mut file = tempfile::NamedTempFile::new_in(dir).map_err(error)?;
    if let Ok(metadata) = fs::symlink_metadata(path) {
        if metadata.is_file() {
            file.as_file()
                .set_permissions(metadata.permissions())
                .map_err(error)?;
        }
    }
    file.write_all(bytes).map_err(error)?;
    file.as_file().sync_all().map_err(error)?;
    Ok(file)
}

fn persist_write(file: tempfile::NamedTempFile, path: &Path, replace: bool) -> AppResult<()> {
    if replace {
        file.persist(path).map_err(error)?;
    } else {
        file.persist_noclobber(path).map_err(error)?;
    }
    Ok(())
}

fn atomic_write(path: &Path, bytes: &[u8], replace: bool) -> AppResult<()> {
    persist_write(prepare_write(path, bytes)?, path, replace)
}

fn copy_figure(root: &Path, source: &Path) -> AppResult<String> {
    let extension = source
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if !matches!(extension.as_str(), "png" | "jpg" | "jpeg" | "pdf") {
        return Err("Choose a PNG, JPEG, or PDF image".into());
    }
    if !source.is_file() {
        return Err("Choose a regular image file".into());
    }
    let directory = relative_file(root, "figures")?;
    fs::create_dir_all(&directory).map_err(error)?;
    let bytes = fs::read(source).map_err(error)?;
    for number in 1..=10000 {
        let name = format!("figure-{number}.{extension}");
        let target = directory.join(&name);
        if target.exists() {
            continue;
        }
        match atomic_write(&target, &bytes, false) {
            Ok(()) => return Ok(format!("figures/{name}")),
            Err(_) if target.exists() => continue,
            Err(err) => return Err(err),
        }
    }
    Err("Could not find an available figure filename".into())
}

#[tauri::command(async)]
fn import_figure(
    state: State<'_, AppState>,
    session_id: u64,
    source: PathBuf,
) -> AppResult<String> {
    let session = state.session.lock().map_err(error)?;
    let project = session
        .as_ref()
        .filter(|s| s.project.session_id == session_id)
        .ok_or("Project changed before the image was imported")?;
    copy_figure(parent(&project.project.path)?, &source)
}

#[tauri::command(async)]
fn save_table_csv(
    state: State<'_, AppState>,
    session_id: u64,
    rows: Vec<Vec<String>>,
) -> AppResult<String> {
    let session = state.session.lock().map_err(error)?;
    let project = session
        .as_ref()
        .filter(|s| s.project.session_id == session_id)
        .ok_or("Project changed before the table was saved")?;
    write_table_csv(parent(&project.project.path)?, &rows)
}

fn write_table_csv(root: &Path, rows: &[Vec<String>]) -> AppResult<String> {
    if rows.is_empty() || rows[0].is_empty() || rows.iter().any(|row| row.len() != rows[0].len()) {
        return Err("Every table row must have the same number of cells".into());
    }
    let csv = rows
        .iter()
        .map(|row| {
            row.iter()
                .map(|cell| format!("\"{}\"", cell.replace('"', "\"\"")))
                .collect::<Vec<_>>()
                .join(",")
        })
        .collect::<Vec<_>>()
        .join("\r\n")
        + "\r\n";
    let directory = relative_file(root, "tables")?;
    fs::create_dir_all(&directory).map_err(error)?;
    for number in 1..=10000 {
        let name = format!("table-{number}.csv");
        let target = directory.join(&name);
        if target.exists() {
            continue;
        }
        match atomic_write(&target, csv.as_bytes(), false) {
            Ok(()) => return Ok(format!("tables/{name}")),
            Err(_) if target.exists() => continue,
            Err(err) => return Err(err),
        }
    }
    Err("Could not find an available table filename".into())
}

#[tauri::command(async)]
fn read_table_csv(state: State<'_, AppState>, session_id: u64, path: String) -> AppResult<String> {
    let session = state.session.lock().map_err(error)?;
    let project = session
        .as_ref()
        .filter(|s| s.project.session_id == session_id)
        .ok_or("Project changed before the table was opened")?;
    let target = relative_file(parent(&project.project.path)?, &path)?;
    if target
        .extension()
        .and_then(|v| v.to_str())
        .map(|v| v.to_ascii_lowercase())
        != Some("csv".into())
    {
        return Err("Choose a project CSV file".into());
    }
    fs::read_to_string(target).map_err(error)
}

#[tauri::command(async)]
fn update_table_csv(
    state: State<'_, AppState>,
    session_id: u64,
    path: String,
    expected: String,
    content: String,
) -> AppResult<()> {
    let session = state.session.lock().map_err(error)?;
    let project = session
        .as_ref()
        .filter(|s| s.project.session_id == session_id)
        .ok_or("Project changed before the table was saved")?;
    let target = relative_file(parent(&project.project.path)?, &path)?;
    if target
        .extension()
        .and_then(|v| v.to_str())
        .map(|v| v.to_ascii_lowercase())
        != Some("csv".into())
    {
        return Err("Choose a project CSV file".into());
    }
    replace_table_if_unchanged(&target, &expected, &content)
}

fn replace_table_if_unchanged(target: &Path, expected: &str, content: &str) -> AppResult<()> {
    if fs::read_to_string(target).map_err(error)? != expected {
        return Err("The CSV changed on disk. Reopen the table to review it.".into());
    }
    atomic_write(target, content.as_bytes(), true)
}

#[tauri::command(async)]
fn open_project(app: AppHandle, state: State<'_, AppState>, path: PathBuf) -> AppResult<Project> {
    let path = path.canonicalize().map_err(error)?;
    let yaml = read_optional(&path)?.ok_or("Thesis file is missing")?;
    let root = engine_root(&app)?;
    let tools = state.tools.lock().map_err(error)?.clone();
    let result = engine(
        &root,
        &tools,
        json!({"mode":"inspect", "path":path, "yaml":yaml}),
    );
    let inspection_available = result
        .as_ref()
        .is_ok_and(|value| value["bibPath"].is_string());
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
        session_id: state.next_session.fetch_add(1, Ordering::Relaxed) + 1,
        path,
        yaml,
        bib_path: name,
        bib: bib.unwrap_or_default(),
    };
    let workspace = Arc::new(tempfile::tempdir().map_err(error)?);
    *state.session.lock().map_err(error)? = Some(Session {
        project: project.clone(),
        bib_exists,
        bibliography_resolved: inspection_available,
        saved_version: 0,
        workspace,
        preview: None,
        export: None,
        typst_worker: Arc::new(Mutex::new(None)),
    });
    Ok(project)
}

#[tauri::command(async)]
fn create_project(app: AppHandle, state: State<'_, AppState>, path: PathBuf) -> AppResult<Project> {
    if fs::read_dir(&path)
        .map_err(error)?
        .next()
        .transpose()
        .map_err(error)?
        .is_some()
    {
        return Err("Choose an empty directory for the new thesis".into());
    }
    let starter: &[(&str, &[u8])] = &[
        ("refs.bib", include_bytes!("../../starter/refs.bib")),
        (
            "figures/temperature_drop.png",
            include_bytes!("../../../figures/temperature_drop.png"),
        ),
        ("thesis.yaml", include_bytes!("../../../thesis.yaml")),
    ];
    let figures = path.join("figures");
    fs::create_dir(&figures).map_err(error)?;
    let mut written = Vec::new();
    for (name, bytes) in starter {
        let target = path.join(name);
        if let Err(failure) = atomic_write(&target, bytes, false) {
            for path in written {
                let _ = fs::remove_file(path);
            }
            let _ = fs::remove_dir(&figures);
            return Err(failure);
        }
        written.push(target);
    }
    open_project(app, state, path.join("thesis.yaml"))
}

#[tauri::command(async)]
fn save_project(
    app: AppHandle,
    state: State<'_, AppState>,
    session_id: u64,
    yaml: String,
    bib: String,
    replace: Option<bool>,
) -> AppResult<Project> {
    let root = engine_root(&app)?;
    let tools = state.tools.lock().map_err(error)?.clone();
    let mut session = state.session.lock().map_err(error)?;
    let session = session
        .as_mut()
        .filter(|s| s.project.session_id == session_id)
        .ok_or("Project changed before saving")?;
    let project = &mut session.project;
    let folder = parent(&project.path)?;
    let current_bib = relative_file(folder, &project.bib_path)?;
    let inspection = engine(
        &root,
        &tools,
        json!({"mode":"inspect", "path":project.path, "yaml":yaml}),
    );
    let next_name = inspection
        .as_ref()
        .ok()
        .and_then(|value| value["bibPath"].as_str().map(str::to_owned))
        .unwrap_or_else(|| project.bib_path.clone());
    if !session.bibliography_resolved && next_name == project.bib_path && bib != project.bib {
        return Err("Configure Python and reopen the project to identify the bibliography before saving its edits".into());
    }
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
    let replace = replace.unwrap_or(false);
    let write_bib = bib != project.bib
        || (replace
            && next_name == project.bib_path
            && session.bib_exists
            && session.bibliography_resolved);
    let write_yaml = yaml != project.yaml || replace;
    let pending_bib = if write_bib {
        fs::create_dir_all(parent(&current_bib)?).map_err(error)?;
        Some(prepare_write(&current_bib, bib.as_bytes())?)
    } else {
        None
    };
    let pending_yaml = if write_yaml {
        Some(prepare_write(&project.path, yaml.as_bytes())?)
    } else {
        None
    };

    if write_bib || write_yaml || next_name != project.bib_path {
        session.export = None;
        session.saved_version += 1;
    }
    if let Some(file) = pending_bib {
        persist_write(file, &current_bib, session.bib_exists || replace)?;
        project.bib = bib;
        session.bib_exists = true;
    }
    if let Some(file) = pending_yaml {
        persist_write(file, &project.path, true)?;
        project.yaml = yaml;
    }
    if inspection
        .as_ref()
        .is_ok_and(|value| value["bibPath"].is_string())
    {
        session.bibliography_resolved = true;
    }
    if next_name != project.bib_path {
        project.bib_path = next_name;
        session.bib_exists = next_content.is_some();
        project.bib = next_content.unwrap_or_default();
    }
    Ok(project.clone())
}

#[tauri::command]
fn get_toolchain(state: State<'_, AppState>) -> AppResult<Toolchain> {
    state.tools.lock().map(|tools| tools.clone()).map_err(error)
}

#[tauri::command(async)]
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
    let mut configured = state.tools.lock().map_err(error)?;
    let config = app.path().app_config_dir().map_err(error)?;
    fs::create_dir_all(&config).map_err(error)?;
    atomic_write(
        &config.join("toolchain.json"),
        &serde_json::to_vec(&tools).map_err(error)?,
        true,
    )?;
    *configured = tools;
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
        for name in ["xelatex", "latexmk", "biber", "typst", "pandoc"] {
            let found = which::which_in(name, Some(&path), &root).ok();
            results.push(json!({"name":name, "ok":found.is_some(),
                "message":found.map(|p| p.display().to_string()).unwrap_or_else(|| format!("{name} was not found"))}));
        }
        for name in ["fontspec.sty", "biblatex.sty", "iso-authoryear.bbx", "tikz.sty"] {
            let found = which::which_in("kpsewhich", Some(&path), &root).ok()
                .and_then(|tool| tool_command(tool).env("PATH", &path).arg(name).output().ok())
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
    session_id: u64,
    revision: u64,
    yaml: String,
    bib: String,
    mode: String,
    trusted: Option<bool>,
    package_ortus: Option<bool>,
    renderer: Option<String>,
) -> AppResult<Value> {
    if !matches!(mode.as_str(), "validate" | "preview" | "export") {
        return Err("Unknown engine operation".into());
    }
    let renderer = renderer.unwrap_or_else(|| "latex".into());
    if !matches!(renderer.as_str(), "latex" | "typst") {
        return Err("Unknown PDF renderer".into());
    }
    if mode != "validate" && !trusted.unwrap_or(false) {
        return Err("Trust this project before compiling".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        // Keep the project workspace alive while also allowing project switches.
        let (path, bib_path, workspace, saved_version, typst_worker) = {
            let session = state.session.lock().map_err(error)?;
            let session = session.as_ref().filter(|s| s.project.session_id == session_id)
                .ok_or("Project changed before the engine started")?;
            (
                session.project.path.clone(),
                session.project.bib_path.clone(),
                Arc::clone(&session.workspace),
                session.saved_version,
                Arc::clone(&session.typst_worker),
            )
        };
        let build_guard = if mode == "validate" { None } else { Some(state.build.lock().map_err(error)?) };
        let root = engine_root(&app)?;
        let tools = state.tools.lock().map_err(error)?.clone();
        if mode == "export" {
            let mut session = state.session.lock().map_err(error)?;
            let active = session.as_mut().filter(|s| s.project.session_id == session_id && s.saved_version == saved_version).ok_or("Project changed before export")?;
            if yaml != active.project.yaml || bib != active.project.bib {
                return Err("Save the thesis and bibliography before exporting".into());
            }
            active.export = None;
        }
        let package_ortus = package_ortus.unwrap_or(false);
        let stage = workspace.path().join(if mode == "export" { "export" } else { "preview" });
        let request = json!({
            "mode":mode, "path":path, "workspace":stage, "yaml":yaml, "bib":bib, "bibPath":bib_path, "packageOrtus":package_ortus, "renderer":renderer,
        });
        let mut result = if mode == "preview" && renderer == "typst" {
            let mut worker = typst_worker.lock().map_err(error)?;
            if worker.as_ref().is_some_and(|worker| worker.tools != tools) {
                *worker = None;
            }
            if worker.is_none() {
                *worker = Some(TypstWorker::start(&root, &tools)?);
            }
            let result = worker.as_mut().expect("worker started").run(&request);
            if result.is_err() {
                *worker = None;
            }
            result?
        } else {
            if mode == "preview" {
                *typst_worker.lock().map_err(error)? = None;
            }
            engine(&root, &tools, request)?
        };
        result["revision"] = json!(revision);
        if result["pdf"] == true {
            let preview_bytes = if mode == "preview" {
                Some(fs::read(stage.join("build/thesis.pdf")).map_err(error)?)
            } else {
                None
            };
            let mut session = state.session.lock().map_err(error)?;
            let session = session.as_mut().filter(|s| s.project.session_id == session_id)
                .ok_or("Project changed while the engine was running")?;
            if let Some(bytes) = preview_bytes {
                session.preview = Some((revision, bytes));
            } else if mode == "export" {
                if session.saved_version != saved_version {
                    return Err("Project was saved again during export. Export the latest revision.".into());
                }
                session.export = Some((revision, package_ortus));
            }
        }
        drop(build_guard);
        Ok(result)
    }).await.map_err(error)?
}

#[tauri::command(async)]
fn stop_typst_watch(state: State<'_, AppState>, session_id: u64) -> AppResult<()> {
    let worker = {
        let session = state.session.lock().map_err(error)?;
        let session = session.as_ref().filter(|s| s.project.session_id == session_id)
            .ok_or("Project changed")?;
        Arc::clone(&session.typst_worker)
    };
    *worker.lock().map_err(error)? = None;
    Ok(())
}

#[tauri::command]
fn read_pdf(
    state: State<'_, AppState>,
    session_id: u64,
    revision: u64,
) -> AppResult<tauri::ipc::Response> {
    let session = state.session.lock().map_err(error)?;
    let (_, bytes) = session
        .as_ref()
        .filter(|s| s.project.session_id == session_id)
        .and_then(|s| s.preview.as_ref())
        .filter(|(id, _)| *id == revision)
        .ok_or("Preview is unavailable")?;
    Ok(tauri::ipc::Response::new(bytes.clone()))
}

#[tauri::command(async)]
fn export_files(
    state: State<'_, AppState>,
    session_id: u64,
    destination: PathBuf,
    package_ortus: bool,
    revision: u64,
    replace: Option<bool>,
) -> AppResult<()> {
    let session = state.session.lock().map_err(error)?;
    let session = session
        .as_ref()
        .filter(|s| {
            s.project.session_id == session_id && s.export == Some((revision, package_ortus))
        })
        .ok_or("Build this revision before exporting")?;
    let build = session.workspace.path().join("export/build");
    if !package_ortus
        && !destination
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("pdf"))
    {
        return Err("Choose a destination with a .pdf extension".into());
    }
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
    if !replace
        && files
            .iter()
            .any(|(_, target)| fs::symlink_metadata(target).is_ok())
    {
        return Err("DESTINATION_EXISTS: export files already exist".into());
    }
    let pending = files
        .into_iter()
        .map(|(source, target)| {
            let file = prepare_write(&target, &fs::read(source).map_err(error)?)?;
            Ok((file, target))
        })
        .collect::<AppResult<Vec<_>>>()?;
    for (file, target) in pending {
        persist_write(file, &target, replace)?;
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
            import_figure,
            save_table_csv,
            read_table_csv,
            update_table_csv,
            open_project,
            create_project,
            save_project,
            set_toolchain,
            get_toolchain,
            check_toolchain,
            run_engine,
            stop_typst_watch,
            read_pdf,
            export_files
        ])
        .run(tauri::generate_context!())
        .expect("start Thesis Editor");
}

#[cfg(test)]
mod tests {
    #[test]
    fn table_edit_rejects_external_changes() {
        let project = tempfile::tempdir().unwrap();
        let path = project.path().join("table.csv");
        std::fs::write(&path, "outside").unwrap();
        assert!(super::replace_table_if_unchanged(&path, "old", "new").is_err());
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "outside");
        super::replace_table_if_unchanged(&path, "outside", "new").unwrap();
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "new");
    }
    #[test]
    fn table_csv_quotes_cells_and_preserves_existing_files() {
        let project = tempfile::tempdir().unwrap();
        let rows = vec![
            vec!["heading".into(), "a,b".into()],
            vec!["quote\"value".into(), "a\nb".into()],
        ];
        assert_eq!(
            super::write_table_csv(project.path(), &rows).unwrap(),
            "tables/table-1.csv"
        );
        assert_eq!(
            super::write_table_csv(project.path(), &rows).unwrap(),
            "tables/table-2.csv"
        );
        assert_eq!(
            std::fs::read_to_string(project.path().join("tables/table-1.csv")).unwrap(),
            "\"heading\",\"a,b\"\r\n\"quote\"\"value\",\"a\nb\"\r\n"
        );
        assert!(super::write_table_csv(project.path(), &[vec!["x".into()], vec![]]).is_err());
    }
    #[test]
    fn image_import_preserves_existing_files() {
        let project = tempfile::tempdir().unwrap();
        let source = tempfile::tempdir().unwrap();
        let image = source.path().join("attēls.png");
        std::fs::write(&image, b"image one").unwrap();
        assert_eq!(
            super::copy_figure(project.path(), &image).unwrap(),
            "figures/figure-1.png"
        );
        std::fs::write(&image, b"image two").unwrap();
        assert_eq!(
            super::copy_figure(project.path(), &image).unwrap(),
            "figures/figure-2.png"
        );
        assert_eq!(
            std::fs::read(project.path().join("figures/figure-1.png")).unwrap(),
            b"image one"
        );
        assert!(super::copy_figure(project.path(), &source.path().join("bad.svg")).is_err());
    }
    use super::*;

    #[test]
    fn embedded_engine_creates_an_independent_resource_directory() {
        let engine = unpack_engine().unwrap();
        for path in [
            "thesis_desktop.py",
            "universities/rtu_ditef/thesis.schema.json",
            "universities/rtu_ditef/rtu.cls",
            "universities/rtu_ditef/renderer.py",
            "universities/rtu_ditef/build.py",
            "universities/rtu_ditef/validator.py",
            "universities/rtu_ditef/templates/main.tex.j2",
        ] {
            assert!(engine.path().join(path).is_file(), "{path}");
        }
    }

    #[test]
    fn atomic_write_requires_permission_to_replace_a_file() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("thesis.yaml");
        atomic_write(&file, b"old", false).unwrap();
        assert!(atomic_write(&file, b"new", false).is_err());
        assert_eq!(fs::read(&file).unwrap(), b"old");
        atomic_write(&file, b"new", true).unwrap();
        assert_eq!(fs::read(&file).unwrap(), b"new");
    }
}
