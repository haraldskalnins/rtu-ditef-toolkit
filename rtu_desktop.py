"""Private JSON stdin/stdout adapter for the desktop app."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import yaml
from jsonschema import Draft7Validator

from rtu_build import LATEXMK, ROOT, package, write_tex
from rtu_render import WORK_TYPES
from rtu_validator import post_validate, pre_validate, read_labels

SCHEMA = Draft7Validator(json.loads((ROOT / "thesis.schema.json").read_text(encoding="utf-8")))


def issue(phase, message, severity="error", **extra):
    return dict(phase=phase, message=str(message), severity=severity, **extra)


def fail(message, phase="project"):
    return {"pdf": False, "diagnostics": [issue(phase, message)]}


def inside(root, name):
    parts = Path(name)
    if parts.is_absolute() or parts.drive or ".." in parts.parts or "\\" in name:
        raise ValueError(f"Use a project-relative path: {name}")
    path = root / parts
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Path leaves the project: {name}")
    return path


def parse(text):
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = dict(line=mark.line + 1, column=mark.column + 1) if mark else {}
        return None, [issue("yaml", getattr(exc, "problem", None) or exc, **location)]
    diagnostics = [
        issue("schema", error.message, path="/" + "/".join(
            str(part).replace("~", "~0").replace("/", "~1") for part in error.absolute_path
        ))
        for error in SCHEMA.iter_errors(data)
    ]
    return data, diagnostics


def bib_name(data):
    return data["meta"].get("bibliography", "refs.bib")


def sync(root, stage, yaml_path, name, request):
    stage.mkdir(parents=True, exist_ok=True)
    desired = {}
    for folder, dirs, files in os.walk(root):
        if Path(folder) == root and (root / "rtu_desktop.py").is_file():
            dirs[:] = [d for d in dirs if d not in {"desktop", "presentations", "tests"}]
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"build", "node_modules", "target", "dist", "__pycache__"} and
                   not (Path(folder) / d).is_symlink()]
        for file in files:
            path = Path(folder) / file
            if (file.startswith(".") or path.is_symlink() or path == yaml_path or
                file == "sample_output.pdf" or not path.is_file()):
                continue
            relative = path.relative_to(root).as_posix()
            desired[relative] = path.read_bytes()
    if name == request["bibPath"] and (inside(root, name).is_file() or request["bib"]):
        desired[name] = request["bib"].encode()
    for resource in ("rtu.cls", "drawing_frame.tex"):
        desired[resource] = (ROOT / resource).read_bytes()
    for path in stage.rglob("*"):
        rel = path.relative_to(stage)
        if rel.parts[0] != "build" and path.is_file() and rel.as_posix() not in desired:
            path.unlink()
    digest = hashlib.sha256()
    for name, content in sorted(desired.items()):
        path = inside(stage, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_bytes() != content:
            path.write_bytes(content)
        digest.update(name.encode() + b"\0" + hashlib.sha256(content).digest())
    digest.update(request["yaml"].encode())
    for name in ("PATH", "TEXINPUTS", "BIBINPUTS"):
        digest.update(os.environ.get(name, "").encode() + b"\0")
    for path in [*ROOT.glob("rtu_*.py"), ROOT / "templates/main.tex.j2"]:
        digest.update(path.read_bytes())
    for executable in ("xelatex", "latexmk", "biber"):
        path = shutil.which(executable)
        if path:
            stat = Path(path).stat()
            digest.update(f"{path}:{stat.st_mtime_ns}:{stat.st_size}".encode())
    return digest.hexdigest()


def validate_assets(data, root):
    name = bib_name(data)
    if not name or Path(name).parts[0] in {"build", "rtu.cls", "drawing_frame.tex"}:
        raise ValueError("Choose a bibliography file outside the build directory")
    inside(root, name)
    for drawing in data.get("drawings", []):
        if drawing.get("file"):
            inside(root, drawing["file"])

    def section(node, depth=0):
        if depth > 2:
            raise ValueError("RTU permits up to three heading levels")
        for block in node.get("content", []):
            if isinstance(block, dict) and block.get("type") == "figure" and block.get("file"):
                inside(root, block["file"])
            if isinstance(block, dict) and block.get("type") == "table":
                if any(len(row) != len(block["columns"]) for row in block["rows"]):
                    raise ValueError("Each table row must match the number of columns")
        for child in node.get("sections", []):
            section(child, depth + 1)

    for node in [data["introduction"], data["conclusions"], *data["chapters"],
                 *data.get("appendices", [])]:
        section(node)


def wait_for_tex(process, deadline):
    parent = os.getenv("RTU_DESKTOP_PARENT")
    if parent and os.name == "nt":
        from ctypes import WinDLL, wintypes
        kernel = WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, int(parent))
    else:
        handle = None
    try:
        while time.monotonic() < deadline:
            if parent:
                if os.name == "nt":
                    alive = handle and kernel.WaitForSingleObject(handle, 0) == 258
                else:
                    alive = os.getppid() == int(parent)
                if not alive:
                    raise TimeoutError
            try:
                return process.wait(timeout=min(0.25, max(0, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                continue
        raise TimeoutError
    finally:
        if handle:
            kernel.CloseHandle(handle)


def stop_tex(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       capture_output=True, check=False)
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def compile_document(data, stage, fingerprint):
    build = stage / "build"
    pdf = build / "thesis.pdf"
    aux = build / "thesis.aux"
    log = build / "thesis.log"
    key = build / "preview.key"
    if key.exists() and key.read_text() == fingerprint and pdf.is_file() and aux.is_file() and log.is_file():
        return
    key.unlink(missing_ok=True)
    pages = read_labels(aux).get("rtu:bodyend", 0)
    deadline = time.monotonic() + 300
    for _ in range(3):
        write_tex(data, pages, stage)
        args = [LATEXMK[0], "-norc", *LATEXMK[1:], "-no-shell-escape", "build/thesis.tex"]
        with (build / "latexmk.out").open("wb") as output:
            process = subprocess.Popen(args, cwd=stage, stdout=output, stderr=subprocess.STDOUT,
                                       start_new_session=os.name != "nt",
                                       creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
            try:
                status = wait_for_tex(process, deadline)
            except (TimeoutError, KeyboardInterrupt):
                stop_tex(process)
                raise ValueError("TeX compilation timed out or the app closed") from None
        if status:
            content = log.read_text(errors="replace") if log.exists() else ""
            errors = [line for line in content.splitlines() if line.startswith("!")]
            if not errors:
                errors = (build / "latexmk.out").read_text(errors="replace").splitlines()[-12:]
            raise ValueError("\n".join(errors[:12]) or f"latexmk exited with status {status}")
        actual = read_labels(aux).get("rtu:bodyend")
        if actual and actual == pages and pdf.is_file():
            key.write_text(fingerprint)
            return
        pages = actual or 0
    raise ValueError("The annotation page count did not converge")


def run(request):
    path = Path(request["path"])
    root = path.parent
    data, diagnostics = parse(request["yaml"])
    if request["mode"] == "inspect":
        # Opening a broken document still allows editing and repair.
        try:
            name = bib_name(data) if data else bib_name(yaml.safe_load(request["yaml"]))
            if not isinstance(name, str) or not name or name == ".":
                raise ValueError("Invalid bibliography path")
            inside(root, name)
        except (ValueError, KeyError, TypeError, yaml.YAMLError):
            name = None
        return dict(bibPath=name)
    if diagnostics:
        return dict(pdf=False, diagnostics=diagnostics)
    validate_assets(data, root)
    name = bib_name(data)
    stage = Path(request["workspace"])
    if request["mode"] == "validate":
        with tempfile.TemporaryDirectory() as scratch:
            validation = Path(scratch)
            source = inside(root, name)
            bibliography = inside(validation, name)
            if source.is_file() or (request["bib"] and name == request["bibPath"]):
                bibliography.parent.mkdir(parents=True, exist_ok=True)
                if name == request["bibPath"]:
                    bibliography.write_bytes(request["bib"].encode())
                else:
                    shutil.copyfile(source, bibliography)
            # Other RTU input checks need the real project files.
            issues = pre_validate(data, root, bibliography=bibliography)
        return dict(pdf=False, diagnostics=rtu_issues("rtu", issues))
    fingerprint = sync(root, stage, path, name, request)
    diagnostics = rtu_issues("rtu", pre_validate(data, stage))
    if any(item["severity"] == "error" for item in diagnostics):
        return dict(pdf=False, diagnostics=diagnostics)
    try:
        compile_document(data, stage, fingerprint)
    except (OSError, ValueError) as exc:
        return dict(pdf=False, diagnostics=[*diagnostics, issue("latex", exc)])
    build = stage / "build"
    checks, _ = post_validate(data, build / "thesis.pdf", build / "thesis.aux",
                              build / "thesis.log", WORK_TYPES[data["meta"]["work_type"]])
    diagnostics.extend(rtu_issues("pdf", checks))
    if request["mode"] == "export":
        if any(item["severity"] == "error" for item in diagnostics):
            return dict(pdf=False, diagnostics=diagnostics)
        shutil.rmtree(build / "ortus", ignore_errors=True)
        if request.get("packageOrtus", True):
            package(data, stage, report_to=sys.stderr)
    return dict(pdf=True, diagnostics=diagnostics)


def rtu_issues(phase, issues):
    return [issue(phase, f"{item.where}: {item.msg}",
                  "error" if item.level == "ERROR" else "warning", rule=item.rule)
            for item in issues]


if __name__ == "__main__":
    try:
        result = run(json.load(sys.stdin))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        result = fail(exc)
    print(json.dumps(result))
