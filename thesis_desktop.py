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
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from universities.active import PROFILE, BUILD_RESOURCES, MAX_SECTION_DEPTH
from thesis_yaml import normalize_content_colons, load_csv_tables

ROOT = Path(__file__).resolve().parent


def issue(phase, message, severity="error", **extra):
    return dict(phase=phase, message=str(message), severity=severity, **extra)


def fail(message, phase="project"):
    return {"pdf": False, "diagnostics": [issue(phase, message)]}


def inside(root, name):
    parts = Path(name)
    if not parts.parts or parts.is_absolute() or parts.drive or ".." in parts.parts or "\\" in name:
        raise ValueError(f"Use a project-relative path: {name}")
    path = root / parts
    try:
        resolved = path.resolve()
    except RuntimeError as exc:
        raise ValueError(f"Unable to resolve project path: {name}") from exc
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"Path leaves the project: {name}")
    return path


class DesktopYamlLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                key = None
            elif isinstance(key_node, ScalarNode):
                key = self.construct_object(key_node)
                if not isinstance(key, str):
                    raise ConstructorError(None, None, "Mapping keys must be strings", key_node.start_mark)
            else:
                raise ConstructorError(None, None, "Mapping keys must be strings", key_node.start_mark)
            if key in keys:
                raise ConstructorError(None, None, "Duplicate mapping key", key_node.start_mark)
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


def check_yaml_aliases(value):
    parents, sizes = set(), {}

    def expanded_size(node):
        if isinstance(node, MappingNode):
            children = (child for pair in node.value for child in pair)
        elif isinstance(node, SequenceNode):
            children = iter(node.value)
        else:
            return 1
        identity = id(node)
        if identity in parents:
            raise ValueError("Recursive YAML aliases are unsupported")
        if identity in sizes:
            return sizes[identity]
        parents.add(identity)
        size = 1
        for child in children:
            size += expanded_size(child)
            if size > 250_000:
                raise ValueError("Expanded YAML document is too large")
        parents.remove(identity)
        sizes[identity] = size
        return size

    expanded_size(value)


def load_yaml(text):
    loader = None
    try:
        loader = DesktopYamlLoader(text)
        node = loader.get_single_node()
        check_yaml_aliases(node)
        data = loader.construct_document(node) if node is not None else None
        normalize_content_colons(node, data, text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = dict(line=mark.line + 1, column=mark.column + 1) if mark else {}
        return None, [issue("yaml", getattr(exc, "problem", None) or exc, **location)]
    except (ValueError, RecursionError) as exc:
        return None, [issue("yaml", exc)]
    finally:
        if loader is not None:
            loader.dispose()
    return data, []




def parse(text):
    from jsonschema import Draft7Validator

    data, diagnostics = load_yaml(text)
    if diagnostics:
        return data, diagnostics
    schema = Draft7Validator(json.loads((PROFILE / "thesis.schema.json").read_text(encoding="utf-8")))
    root_node = yaml.compose(text, Loader=DesktopYamlLoader)

    def location(error):
        node = root_node
        path = list(error.absolute_path)
        if (error.validator == "oneOf" and isinstance(error.instance, dict)
                and isinstance(error.instance.get("type"), str) and error.instance.get("type") in {"figure", "table", "equation"}
                and "id" in error.instance and not isinstance(error.instance["id"], str)):
            path.append("id")
        for part in path:
            if isinstance(node, MappingNode):
                child = next((value for key, value in node.value if key.value == str(part)), None)
            elif isinstance(node, SequenceNode) and isinstance(part, int) and 0 <= part < len(node.value):
                child = node.value[part]
            else:
                child = None
            if child is None:
                break
            node = child
        if node is None:
            return {}
        return {"line": node.start_mark.line + 1, "column": node.start_mark.column + 1}
    def schema_message(error):
        value = error.instance
        path = list(error.absolute_path)
        if (error.validator == "oneOf" and isinstance(value, dict)
                and isinstance(value.get("type"), str) and value.get("type") in {"figure", "table", "equation"}
                and "id" in value and not isinstance(value["id"], str)):
            return (f"The {value['type']} ID must be text, not a number. "
                    "Use an identifier such as 'id: temperature'; numbering is automatic.")
        if error.validator == "oneOf" and isinstance(value, dict) and isinstance(value.get("type"), str):
            details = [item for item in error.context if item.validator in {"required", "type", "enum"}]
            if details:
                return f"Invalid {value['type']} block: {details[0].message}"
            if value.get("type") == "table":
                return "A table needs either a CSV path or both columns and rows, but not both."
            return f"Invalid {value['type']} block. Check its required fields and values."
        if (error.validator == "oneOf" and isinstance(value, dict) and "type" not in value
                and len(value) == 1 and len(path) >= 2 and path[-2] == "content"
                and isinstance(next(iter(value)), str)):
            return ("This paragraph was read as a YAML mapping, often because it contains ': '. "
                    "Use a block scalar (- >-) for the paragraph or quote the whole text.")
        return error.message

    try:
        return data, [
            issue("schema", schema_message(error), path="".join(
                "/" + str(part).replace("~", "~0").replace("/", "~1") for part in error.absolute_path
            ), **location(error))
            for error in schema.iter_errors(data)
        ]
    except RecursionError:
        return None, [issue("schema", "YAML nesting is too deep")]


def bib_name(data):
    return data["meta"].get("bibliography", "refs.bib")


def sync(root, stage, yaml_path, name, assets, request):
    stage.mkdir(parents=True, exist_ok=True)
    desired = {}
    for folder, dirs, files in os.walk(root):
        if Path(folder) == root and (root / "thesis_desktop.py").is_file():
            dirs[:] = [d for d in dirs if d not in {"desktop", "presentations", "tests"}]
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"build", "node_modules", "target", "dist", "__pycache__"} and
                   not (Path(folder) / d).is_symlink()]
        for file in files:
            path = Path(folder) / file
            if (file.startswith(".") or path.is_symlink() or path == yaml_path or
                file == "sample_output.pdf" or not path.is_file()):
                continue
            relative = path.relative_to(root).as_posix()
            desired[relative] = path
    for asset in assets:
        path = inside(root, asset)
        if path.is_file():
            desired[path.relative_to(root).as_posix()] = path

    bib = inside(root, name)
    if Path(name) == Path(request["bibPath"]) and (bib.is_file() or request["bib"]):
        desired[bib.relative_to(root).as_posix()] = request["bib"].encode()
    for resource in BUILD_RESOURCES:
        desired[resource] = PROFILE / resource

    # Delete stale files before updates and remove a stale directory when the
    # source project has replaced it with a file.
    for path in sorted(stage.rglob("*"), key=lambda entry: len(entry.parts), reverse=True):
        rel = path.relative_to(stage)
        if rel.parts[0] == "build":
            continue
        if path.is_symlink() or (path.is_file() and rel.as_posix() not in desired):
            path.unlink()
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()

    digest = hashlib.sha256()
    for name, source in sorted(desired.items()):
        path = inside(stage, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        content = source.read_bytes() if isinstance(source, Path) else source
        if not path.exists() or path.read_bytes() != content:
            path.write_bytes(content)
        digest.update(name.encode() + b"\0" + hashlib.sha256(content).digest())
    digest.update(request["yaml"].encode())
    for path in [*sorted(ROOT.glob("thesis_*.py")), *sorted(p for p in PROFILE.rglob("*") if p.is_file() and "__pycache__" not in p.parts)]:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def tex_toolchain_fingerprint():
    digest = hashlib.sha256()
    for name in ("PATH", "TEXINPUTS", "BIBINPUTS", "TEXMFCNF"):
        digest.update(os.environ.get(name, "").encode() + b"\0")
    for executable in ("xelatex", "latexmk", "biber", "xdvipdfmx"):
        path = shutil.which(executable)
        if path:
            stat = Path(path).stat()
            digest.update(f"{path}:{stat.st_mtime_ns}:{stat.st_size}".encode() + b"\0")
    return digest.hexdigest()


def validate_assets(data, root):
    name = bib_name(data)
    if not name or not Path(name).parts:
        raise ValueError("Choose a project-relative bibliography file")
    assets = {name}
    for drawing in data.get("drawings", []):
        if drawing.get("file"):
            assets.add(drawing["file"])

    def section(node, depth=None):
        if depth is not None and depth > MAX_SECTION_DEPTH:
            raise ValueError(f"This profile permits up to {MAX_SECTION_DEPTH + 1} heading levels")
        for block in node.get("content", []):
            if isinstance(block, dict) and block.get("type") == "figure" and block.get("file"):
                assets.add(block["file"])
            if isinstance(block, dict) and block.get("type") == "table":
                if block.get("csv"):
                    assets.add(block["csv"])
                if any(len(row) != len(block["columns"]) for row in block["rows"]):
                    raise ValueError("Each table row must match the number of columns")
        if depth is not None:
            for child in node.get("sections", []):
                section(child, depth + 1)

    for node in [data["introduction"], data["conclusions"], *data.get("appendices", [])]:
        section(node)
    for chapter in data["chapters"]:
        section(chapter, 0)

    for name in assets:
        if Path(name).parts and Path(name).parts[0].casefold() in {"build", *(resource.casefold() for resource in BUILD_RESOURCES)}:
            raise ValueError(f"Project file path is reserved: {name}")
        inside(root, name)
    return assets


def wait_for_tex(process, deadline):
    parent = os.getenv("THESIS_DESKTOP_PARENT")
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
                       capture_output=True, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def compile_document(data, stage, fingerprint):
    from thesis_build import LATEXMK, write_tex
    from universities.active import read_labels

    build = stage / "build"
    pdf = build / "thesis.pdf"
    aux = build / "thesis.aux"
    log = build / "thesis.log"
    key = build / "preview.key"
    toolchain = tex_toolchain_fingerprint()
    expected_key = f"{toolchain} {fingerprint}"
    previous_key = key.read_text(encoding="utf-8", errors="replace") if key.is_file() else ""
    if previous_key == expected_key and pdf.is_file() and aux.is_file() and log.is_file():
        return
    key.unlink(missing_ok=True)
    # latexmk uses file dependencies and timestamps to decide whether to run.
    # A TeX binary or search path changing does not update those dependencies.
    force = pdf.is_file() and previous_key.partition(" ")[0] != toolchain
    pages = read_labels(aux).get("rtu:bodyend", 0)
    deadline = time.monotonic() + 300
    for _ in range(3):
        write_tex(data, pages, stage)
        args = [LATEXMK[0], "-norc", *LATEXMK[1:], "-no-shell-escape"]
        if force:
            args.append("-g")
            force = False
        args.append("build/thesis.tex")
        with (build / "latexmk.out").open("wb") as output:
            process = subprocess.Popen(args, cwd=stage, stdout=output, stderr=subprocess.STDOUT,
                                       start_new_session=os.name != "nt",
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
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
            key.write_text(expected_key, encoding="utf-8")
            return
        pages = actual or 0
    raise ValueError("The annotation page count did not converge")


def run(request, watcher=None):
    path = Path(request["path"])
    root = path.parent
    if request["mode"] == "inspect":
        data, _ = load_yaml(request["yaml"])
        # Opening a broken document still allows editing and repair.
        try:
            name = bib_name(data)
            if not isinstance(name, str) or not name or name == ".":
                raise ValueError("Invalid bibliography path")
            inside(root, name)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            name = None
        return dict(bibPath=name)

    from universities.active import pre_validate
    data, diagnostics = parse(request["yaml"])
    if diagnostics:
        return dict(pdf=False, diagnostics=diagnostics)
    try:
        load_csv_tables(data, root)
    except ValueError as exc:
        def find_csv(node):
            if isinstance(node, MappingNode):
                for key, value in node.value:
                    if key.value == "csv" and isinstance(value, ScalarNode) and value.value in str(exc):
                        return value.start_mark
                    found = find_csv(value)
                    if found:
                        return found
            elif isinstance(node, SequenceNode):
                for child in node.value:
                    found = find_csv(child)
                    if found:
                        return found
            return None
        mark = find_csv(yaml.compose(request["yaml"], Loader=DesktopYamlLoader))
        location = {"line": mark.line + 1, "column": mark.column + 1} if mark else {}
        return {"pdf": False, "diagnostics": [issue("table", exc, **location)]}
    assets = validate_assets(data, root)
    name = bib_name(data)
    stage = Path(request["workspace"])
    if request["mode"] == "validate":
        with tempfile.TemporaryDirectory() as scratch:
            validation = Path(scratch)
            source = inside(root, name)
            bibliography = inside(validation, name)
            if source.is_file() or (request["bib"] and Path(name) == Path(request["bibPath"])):
                bibliography.parent.mkdir(parents=True, exist_ok=True)
                if Path(name) == Path(request["bibPath"]):
                    bibliography.write_bytes(request["bib"].encode())
                else:
                    shutil.copyfile(source, bibliography)
            # Other RTU input checks need the real project files.
            issues = pre_validate(data, root, bibliography=bibliography)
        return dict(pdf=False, diagnostics=rtu_issues("rtu", issues))
    fingerprint = sync(root, stage, path, name, assets, request)
    diagnostics = rtu_issues("rtu", pre_validate(data, stage))
    if any(item["severity"] == "error" for item in diagnostics):
        return dict(pdf=False, diagnostics=diagnostics)
    renderer = request.get("renderer", "latex")
    labels = None
    try:
        if renderer == "typst":
            from thesis_typst import compile_typst

            (stage / "build" / "preview.key").unlink(missing_ok=True)
            labels = watcher.compile(data, stage) if watcher else compile_typst(data, stage)
        else:
            compile_document(data, stage, fingerprint)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return dict(pdf=False, diagnostics=[*diagnostics, issue(renderer, exc)])
    from pypdf.errors import PdfReadError
    from thesis_build import package
    from universities.active import WORK_TYPES, post_validate

    build = stage / "build"
    try:
        checks, _ = post_validate(data, build / "thesis.pdf", build / "thesis.aux",
                                  build / "thesis.log", WORK_TYPES[data["meta"]["work_type"]], labels=labels)
    except (PdfReadError, IndexError) as exc:
        (build / "preview.key").unlink(missing_ok=True)
        (build / "thesis.pdf").unlink(missing_ok=True)
        return dict(pdf=False, diagnostics=[*diagnostics, issue("pdf", exc)])
    diagnostics.extend(rtu_issues("pdf", checks))
    if request["mode"] == "export":
        if any(item["severity"] == "error" for item in diagnostics):
            return dict(pdf=False, diagnostics=diagnostics)
        ortus = build / "ortus"
        if ortus.exists():
            shutil.rmtree(ortus)
        if request.get("packageOrtus", True):
            try:
                package(data, stage, report_to=sys.stderr)
            except PdfReadError as exc:
                return dict(pdf=False, diagnostics=[*diagnostics, issue("export", exc)])
    return dict(pdf=True, diagnostics=diagnostics)


def rtu_issues(phase, issues):
    return [issue(phase, f"{item.where}: {item.msg}",
                  "error" if item.level == "ERROR" else "warning", rule=item.rule)
            for item in issues]


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--watch-server":
        from thesis_typst import TypstWatcher

        watcher = TypstWatcher()
        try:
            for line in sys.stdin:
                try:
                    result = run(json.loads(line), watcher)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    result = fail(exc)
                print(json.dumps(result), flush=True)
        finally:
            watcher.close()
    else:
        try:
            result = run(json.load(sys.stdin))
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            result = fail(exc)
        print(json.dumps(result))
