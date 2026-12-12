import { lazy, Suspense, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { ask, open, save } from '@tauri-apps/plugin-dialog';
import type { Jump } from './Editor';
import { getOutline } from './outline';
import { contentHeader, diagnosticLine, tableAtLine, updateInlineTable, type EditableTable } from './content';
import { formatCsv, parseCsv } from './csv';
import { visualFields, replaceVisualField, type VisualField } from './visual';
import { clearRecovery, readRecovery, writeRecovery } from './recovery';
import { hasErrors, runEngine, type Diagnostic, type Project, type Renderer, type Snapshot, type ToolStatus } from './engine';

const Editor = lazy(() => import('./Editor'));
const PdfPreview = lazy(() => import('./PdfPreview'));

type Draft = Snapshot & { revision: number; sessionId: number };
type Preview = { revision: number; draftRevision: number; outline: ReturnType<typeof getOutline> };
type Toolchain = { python: string | null; texBin: string | null };

const emptyDraft: Draft = { revision: 0, sessionId: 0, yaml: '', bib: '' };
const fileName = (path: string) => path.split(/[/\\]/).pop() || path;
const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);

export default function App() {
  const [project, setProject] = useState<Project | null>(null);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [tab, setTab] = useState<'yaml' | 'bib' | 'schema'>('yaml');
  const [visual, setVisual] = useState(false);
  const [screenReader, setScreenReader] = useState(false);
  const [figureInsert, setFigureInsert] = useState<{ path: string; id: string; line: number } | null>(null);
  const [tableInsert, setTableInsert] = useState<{ id: string; caption: string; csv: string; line: number } | null>(null);
  const [editingTable, setEditingTable] = useState<{ kind: 'csv'; path: string; original: string } | { kind: 'inline'; table: Extract<EditableTable, { kind: 'inline' }>; source: string } | null>(null);
  const [tableLine, setTableLine] = useState<number | null>(null);
  const [outlineWidth, setOutlineWidth] = useState(180);
  const [editorRatio, setEditorRatio] = useState(50);
  const workspaceRef = useRef<HTMLElement>(null);
  const [tableRows, setTableRows] = useState<string[][] | null>(null);
  const [tableCaption, setTableCaption] = useState('');
  const [tableError, setTableError] = useState('');
  const [savingTable, setSavingTable] = useState(false);
  const [jump, setJump] = useState<Jump | null>(null);
  const [diagnostics, setDiagnostics] = useState<Diagnostic[]>([]);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [lastPreviewRequest, setLastPreviewRequest] = useState<number | null>(null);
  const [validating, setValidating] = useState(false);
  const [building, setBuilding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [trusted, setTrusted] = useState(false);
  const [followCursor, setFollowCursor] = useState(true);
  const [cursorLine, setCursorLine] = useState(1);
  const [autoPreview, setAutoPreview] = useState(true);
  const [showSetup, setShowSetup] = useState(false);
  const [toolStatus, setToolStatus] = useState<ToolStatus[]>([]);
  const [message, setMessage] = useState('');
  const [python, setPython] = useState('');
  const [texBin, setTexBin] = useState('');
  const [renderer, setRenderer] = useState<Renderer>('latex');
  const currentRenderer = useRef<Renderer>('latex');
  const [toolchainLoaded, setToolchainLoaded] = useState(false);
  const [setupVersion, setSetupVersion] = useState(0);
  const revision = useRef(0);
  const latest = useRef(emptyDraft);
  const pending = useRef<Draft | null>(null);
  const buildingRef = useRef(false);
  const busyRef = useRef(false);
  const dirtyRef = useRef(false);
  const confirmingClose = useRef(false);
  const projectRef = useRef<Project | null>(null);
  const validatingRef = useRef(false);
  const pendingValidation = useRef<(() => Promise<void>) | null>(null);
  const builtOrQueued = useRef<number | null>(null);
  const compileDiagnosticsRevision = useRef<number | null>(null);

  const dirty = project !== null && (project.yaml !== draft.yaml || project.bib !== draft.bib);
  const deferredYaml = useDeferredValue(draft.yaml);
  const outline = useMemo(() => getOutline(deferredYaml), [deferredYaml]);
  const outlineCurrent = deferredYaml === draft.yaml;
  const visualEntries = useMemo(() => visual && tab === 'yaml' ? visualFields(draft.yaml) : null, [visual, tab, draft.yaml]);

  const activeSection = outlineCurrent && outline.filter((entry) => entry.firstLine <= cursorLine && cursorLine <= entry.lastLine).at(-1);
  const followDestination = followCursor && tab === 'yaml' && activeSection &&
    preview?.outline.some((entry) => entry.destination === activeSection.destination && entry.title === activeSection.title)
    ? `rtu-follow-${activeSection.destination}` : null;

  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);
  useEffect(() => { projectRef.current = project; }, [project]);

  useEffect(() => {
    if (!project || draft.sessionId !== project.sessionId) return;
    try {
      if (dirty) writeRecovery(localStorage, project.path, { yaml: draft.yaml, bib: draft.bib, savedYaml: project.yaml, savedBib: project.bib });
      else clearRecovery(localStorage, project.path);
    } catch (error) {
      setMessage(`Recovery copy could not be stored: ${errorText(error)}`);
    }
  }, [project, draft, dirty]);

  const refreshToolchain = useCallback(async () => {
    try {
      setToolStatus(await invoke<ToolStatus[]>('check_toolchain'));
    } catch (error) {
      setMessage(errorText(error));
    }
  }, []);

  useEffect(() => { void refreshToolchain(); }, [refreshToolchain]);

  useEffect(() => {
    void invoke<Toolchain>('get_toolchain').then((settings) => {
      setPython(settings.python ?? '');
      setTexBin(settings.texBin ?? '');
      setToolchainLoaded(true);
    }).catch((error: unknown) => setMessage(errorText(error)));
  }, []);

  useEffect(() => {
    const window = getCurrentWindow();
    const listener = window.onCloseRequested(async (event) => {
      if (confirmingClose.current) {
        event.preventDefault();
        return;
      }
      if (!dirtyRef.current) return;
      confirmingClose.current = true;
      try {
        const discard = await ask('Close this project and discard unsaved changes?', {
          title: 'Unsaved changes',
          kind: 'warning',
        });
        if (!discard) event.preventDefault();
        else if (projectRef.current) clearRecovery(localStorage, projectRef.current.path);
      } catch (error) {
        event.preventDefault();
        setMessage(errorText(error));
      } finally {
        confirmingClose.current = false;
      }
    });
    void listener.catch((error: unknown) => setMessage(errorText(error)));
    return () => { void listener.then((unlisten) => unlisten()).catch(() => undefined); };
  }, []);

  const publishDraft = useCallback((snapshot: Snapshot, sessionId = latest.current.sessionId) => {
    const next = { ...snapshot, sessionId, revision: ++revision.current };
    latest.current = next;
    pending.current = null;
    setDraft(next);
    return next;
  }, []);

  const queuePreview = useCallback(async (snapshot: Draft) => {
    if (snapshot.revision !== latest.current.revision || busyRef.current) return;
    if (builtOrQueued.current === snapshot.revision) return;
    pending.current = snapshot;
    builtOrQueued.current = snapshot.revision;
    if (buildingRef.current) return;
    buildingRef.current = true;
    setBuilding(true);
    try {
      while (pending.current) {
        const job = pending.current;
        pending.current = null;
        const buildRevision = ++revision.current;
        setLastPreviewRequest(buildRevision);
        try {
          const result = await runEngine(job, job.sessionId, buildRevision, 'preview', true, undefined, currentRenderer.current);
          if (job.revision !== latest.current.revision) continue;
          compileDiagnosticsRevision.current = job.revision;
          setDiagnostics(result.diagnostics);
          if (result.pdf) {
            setPreview({ revision: buildRevision, draftRevision: job.revision, outline: getOutline(job.yaml) });
          } else builtOrQueued.current = null;
        } catch (error) {
          if (job.revision === latest.current.revision) {
            compileDiagnosticsRevision.current = job.revision;
            setDiagnostics([{ phase: 'engine', severity: 'error', message: errorText(error) }]);
            builtOrQueued.current = null;
          }
        }
      }
    } finally {
      buildingRef.current = false;
      setBuilding(false);
    }
  }, []);

  const queueValidation = useCallback(async (validate: () => Promise<void>) => {
    pendingValidation.current = validate;
    if (validatingRef.current) return;
    validatingRef.current = true;
    try {
      while (pendingValidation.current) {
        const job = pendingValidation.current;
        pendingValidation.current = null;
        await job();
      }
    } finally {
      validatingRef.current = false;
    }
  }, []);

  const projectPath = project?.path;
  useEffect(() => {
    if (!projectPath || busy) {
      setValidating(false);
      return;
    }
    let active = true;
    let previewTimer: ReturnType<typeof setTimeout>;
    const eligibleAt = performance.now() + 650;
    setValidating(true);
    const validate = async () => {
      try {
        const result = await runEngine(draft, draft.sessionId, draft.revision, 'validate', false);
        if (!active || draft.revision !== latest.current.revision) return;
        if (compileDiagnosticsRevision.current !== draft.revision) {
          setDiagnostics(result.diagnostics);
        }
        if (trusted && autoPreview && !hasErrors(result.diagnostics)) {
          previewTimer = setTimeout(() => { void queuePreview(draft); }, Math.max(0, eligibleAt - performance.now()));
        }
      } catch (error) {
        if (active && draft.revision === latest.current.revision &&
            compileDiagnosticsRevision.current !== draft.revision) {
          setDiagnostics([{ phase: 'engine', severity: 'error', message: errorText(error) }]);
        }
      } finally {
        if (active) setValidating(false);
      }
    };
    const validationTimer = setTimeout(() => { void queueValidation(validate); }, 250);
    return () => {
      active = false;
      if (pendingValidation.current === validate) pendingValidation.current = null;
      clearTimeout(validationTimer);
      clearTimeout(previewTimer);
    };
  }, [autoPreview, busy, draft, projectPath, queuePreview, queueValidation, setupVersion, trusted]);

  function edit(document: 'yaml' | 'bib', text: string) {
    setMessage('');
    setDiagnostics([]);
    dirtyRef.current = true;
    publishDraft({ ...latest.current, [document]: text });
  }

  async function addFigure() {
    if (!project || busy) return;
    const line = tab === 'yaml' ? contentHeader(draft.yaml, cursorLine) : null;
    if (line === null) {
      setMessage('Place the YAML cursor inside a content section, then select Add image.');
      return;
    }
    try {
      const currentRevision = latest.current.revision;
      const source = await open({ title: 'Choose an image', filters: [{ name: 'Images', extensions: ['png', 'jpg', 'jpeg', 'pdf'] }] });
      if (typeof source !== 'string') return;
      if (currentRevision !== latest.current.revision) throw new Error('The document changed. Select the image again.');
      const path = await invoke<string>('import_figure', { sessionId: project.sessionId, source });
      if (currentRevision !== latest.current.revision) throw new Error(`The document changed. The copied image is at ${path}; insert it manually.`);
      setTab('yaml');
      setVisual(false);
      setFigureInsert({ path, id: `figure-${Date.now()}`, line });
      setMessage('Image copied to the project. Edit its caption and add a reference in the text.');
    } catch (error) {
      setMessage(errorText(error));
    }
  }

  function addTable() {
    const line = tab === 'yaml' ? contentHeader(draft.yaml, cursorLine) : null;
    if (line === null) {
      setMessage('Place the YAML cursor inside a content section, then select Add table.');
      return;
    }
    setTableLine(line);
    setEditingTable(null);
    setTableCaption('');
    setTableError('');
    setTableRows([['', ''], ['', '']]);
  }

  async function editTable() {
    if (!project || tab !== 'yaml') return;
    const table = tableAtLine(draft.yaml, cursorLine);
    if (!table) { setMessage('Place the YAML cursor inside a supported table, then select Edit table.'); return; }
    try {
      if (table.kind === 'csv') {
        const original = await invoke<string>('read_table_csv', { sessionId: project.sessionId, path: table.csv });
        setTableRows(parseCsv(original));
        setEditingTable({ kind: 'csv', path: table.csv, original });
      } else {
        setTableRows(table.rows);
        setEditingTable({ kind: 'inline', table, source: draft.yaml });
      }
      setTableCaption(table.caption);
      setTableError('');
    } catch (error) { setMessage(errorText(error)); }
  }

  async function insertTable() {
    if (savingTable) return;
    if (!project || !tableRows || (!editingTable && tableLine === null) || !tableCaption.trim() || tableRows[0].some((cell) => !cell.trim())) {
      setTableError('Enter a table caption and all column headings.');
      return;
    }
    setSavingTable(true);
    setTableError('');
    try {
      const path = editingTable?.kind === 'csv' ? editingTable.path : editingTable ? '' : await invoke<string>('save_table_csv', { sessionId: project.sessionId, rows: tableRows });
      if (editingTable?.kind === 'csv') {
        await invoke('update_table_csv', { sessionId: project.sessionId, path, expected: editingTable.original, content: formatCsv(tableRows) });
        publishDraft(latest.current);
      } else if (editingTable?.kind === 'inline') {
        if (latest.current.yaml !== editingTable.source) throw new Error('The document changed. Reopen the table to edit it.');
        edit('yaml', updateInlineTable(editingTable.source, editingTable.table, tableRows));
      } else {
        setTableInsert({ id: `table-${Date.now()}`, caption: tableCaption, csv: path, line: tableLine! });
      }
      setTableRows(null);
      setMessage(editingTable?.kind === 'inline' ? 'Table updated in YAML.' : `Table saved to ${path}.`);
    } catch (error) {
      setTableError(errorText(error));
    } finally {
      setSavingTable(false);
    }
  }

  async function projectAction(action: 'open' | 'create') {
    if (busyRef.current || buildingRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      if (dirtyRef.current) {
        if (!await ask('Discard unsaved changes and switch projects?', { title: 'Unsaved changes', kind: 'warning' })) return;
      }
      const path = await open(action === 'create'
        ? { title: 'Choose a folder for the thesis files', directory: true }
        : { title: 'Open a thesis YAML file', filters: [{ name: 'YAML thesis', extensions: ['yaml', 'yml'] }] });
      if (typeof path !== 'string') return;
      const loaded = await invoke<Project>(action === 'create' ? 'create_project' : 'open_project', { path });
      if (project && project.path !== loaded.path) clearRecovery(localStorage, project.path);
      const recovery = readRecovery(localStorage, loaded.path);
      let recovered: Snapshot | null = null;
      if (recovery && (recovery.yaml !== loaded.yaml || recovery.bib !== loaded.bib)) {
        const changed = recovery.savedYaml !== loaded.yaml || recovery.savedBib !== loaded.bib;
        if (await ask(changed ? 'A recovery copy exists, but the project files have changed since it was created. Restore the recovery copy as unsaved edits?' : 'Restore unsaved edits from the recovery copy?', { title: 'Recover unsaved work', kind: 'warning' })) recovered = recovery;
        else clearRecovery(localStorage, loaded.path);
      }
      setProject(loaded);
      setFigureInsert(null);
      setTableInsert(null);
      setTableRows(null);
      setPreview(null);
      setLastPreviewRequest(null);
      setCursorLine(1);
      setTrusted(false);
      setDiagnostics([]);
      setJump(null);
      setTab('yaml');
      setVisual(false);
      setMessage('');
      dirtyRef.current = false;
      publishDraft(recovered ?? { yaml: loaded.yaml, bib: loaded.bib }, loaded.sessionId);
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function saveDraft(snapshot: Draft, automatic = false): Promise<Project | null> {
    const args = { yaml: snapshot.yaml, bib: snapshot.bib, sessionId: snapshot.sessionId };
    let saved: Project;
    try {
      saved = await invoke<Project>('save_project', args);
    } catch (error) {
      const detail = errorText(error);
      if (!/EXTERNAL_CHANGE|changed on disk|modified outside/i.test(detail)) throw error;
      if (automatic) throw new Error('Autosave stopped: a project file changed on disk. Save manually to resolve it.');
      if (!await ask('A project file changed on disk. Overwrite it with the editor contents?', {
        title: 'External file change',
        kind: 'warning',
      })) return null;
      saved = await invoke<Project>('save_project', { ...args, replace: true });
    }
    setProject(saved);
    if (snapshot.revision === latest.current.revision) {
      dirtyRef.current = false;
      if (saved.bib !== snapshot.bib || saved.yaml !== snapshot.yaml) {
        publishDraft({ yaml: saved.yaml, bib: saved.bib });
      }
    }
    return saved;
  }

  async function saveProject() {
    if (!project || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      if (await saveDraft(latest.current)) setMessage('Project saved.');
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  const autosaveAction = useRef<() => void>(() => {});
  autosaveAction.current = () => {
    if (!project || !dirtyRef.current || busyRef.current || buildingRef.current || tableRows) return;
    busyRef.current = true;
    setBusy(true);
    void saveDraft(latest.current, true).then((saved) => {
      if (saved) setMessage('Autosaved.');
    }).catch((error: unknown) => setMessage(errorText(error))).finally(() => {
      busyRef.current = false;
      setBusy(false);
    });
  };
  useEffect(() => {
    if (!projectPath) return;
    const timer = setInterval(() => autosaveAction.current(), 5 * 60 * 1000);
    return () => clearInterval(timer);
  }, [projectPath]);

  async function trustProject() {
    if (trusted) return true;
    const allowed = await ask('This project can contain raw LaTeX or Typst. Compile only files you trust. Enable compilation for this session?', {
      title: 'Trust this project',
      kind: 'warning',
    });
    if (allowed) setTrusted(true);
    return allowed;
  }

  async function enableCompilation(build: boolean) {
    if (!project || busyRef.current || buildingRef.current) return;
    busyRef.current = true;
    setBusy(true);
    let allowed = false;
    try {
      allowed = await trustProject();
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
    if (allowed && build) {
      builtOrQueued.current = null;
      void queuePreview(latest.current);
    }
  }

  async function exportProject(packageOrtus: boolean) {
    if (!project || busyRef.current || buildingRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      if (!await trustProject()) return;
      const snapshot = latest.current;
      const saved = await saveDraft(snapshot);
      if (!saved) return;
      const savedRevision = latest.current.revision;
      const exportRevision = ++revision.current;
      setMessage('Building final PDF…');
      const result = await runEngine({ yaml: saved.yaml, bib: saved.bib }, saved.sessionId, exportRevision, 'export', true, packageOrtus, currentRenderer.current);
      if (latest.current.revision === savedRevision) {
        compileDiagnosticsRevision.current = savedRevision;
        setDiagnostics(result.diagnostics);
      }
      if (!result.pdf || hasErrors(result.diagnostics)) {
        setMessage('Export blocked. Review the build diagnostics.');
        return;
      }
      const destination = packageOrtus
        ? await open({ title: 'Choose a folder for the ORTUS files', directory: true })
        : await save({ title: 'Export thesis PDF', defaultPath: 'thesis.pdf', filters: [{ name: 'PDF', extensions: ['pdf'] }] });
      if (typeof destination !== 'string') {
        setMessage('Export cancelled.');
        return;
      }
      const args = { destination, packageOrtus, revision: exportRevision, sessionId: saved.sessionId };
      try {
        await invoke('export_files', args);
      } catch (error) {
        if (!/DESTINATION_EXISTS|already exists/i.test(errorText(error))) throw error;
        if (!await ask('Replace the existing files at this destination?', { title: 'Replace export files?', kind: 'warning' })) {
          setMessage('Export cancelled.');
          return;
        }
        await invoke('export_files', { ...args, replace: true });
      }
      setMessage(packageOrtus ? 'ORTUS files exported.' : 'PDF exported.');
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function browseToolchain(directory: boolean) {
    try {
      const path = await open({ directory });
      if (typeof path === 'string') {
        if (directory) setTexBin(path);
        else setPython(path);
      }
    } catch (error) {
      setMessage(errorText(error));
    }
  }

  async function applyToolchain() {
    if (!toolchainLoaded || busyRef.current || buildingRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      await invoke('set_toolchain', { python: python || null, texBin: texBin || null });
      setMessage('');
      builtOrQueued.current = null;
      compileDiagnosticsRevision.current = null;
      setSetupVersion((previous) => previous + 1);
      await refreshToolchain();
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  function goTo(line: number, column = 1) {
    setVisual(false);
    setJump({ line, column });
    setTab('yaml');
  }

  function diagnosticLocation(diagnostic: Diagnostic): { line: number; column: number } | null {
    if (diagnostic.line) return { line: diagnostic.line, column: diagnostic.column || 1 };
    const line = diagnosticLine(getOutline(latest.current.yaml), diagnostic.message);
    return line ? { line, column: 1 } : null;
  }

  function formatText(field: VisualField, input: HTMLTextAreaElement | null, marker: '*' | '**') {
    if (!input) return;
    const start = input.selectionStart, end = input.selectionEnd;
    const selected = field.value.slice(start, end) || 'text';
    const value = field.value.slice(0, start) + marker + selected + marker + field.value.slice(end);
    edit('yaml', replaceVisualField(draft.yaml, field, value));
    requestAnimationFrame(() => { input.focus(); input.setSelectionRange(start + marker.length, start + marker.length + selected.length); });
  }

  function resizePane(kind: 'outline' | 'editor', clientX: number) {
    const bounds = workspaceRef.current?.getBoundingClientRect();
    if (!bounds) return;
    if (kind === 'outline') {
      setOutlineWidth(Math.max(90, Math.min(300, bounds.width - 400, clientX - bounds.left)));
    } else {
      const available = bounds.width - outlineWidth - 12;
      if (available <= 360) return;
      const width = Math.max(180, Math.min(available - 180, clientX - bounds.left - outlineWidth - 6));
      setEditorRatio(width / available * 100);
    }
  }

  function divider(kind: 'outline' | 'editor') {
    return <div className="pane-divider" role="separator" aria-label={kind === 'outline' ? 'Resize outline' : 'Resize editor and preview'}
      aria-orientation="vertical" tabIndex={0}
      onPointerDown={(event) => { event.currentTarget.setPointerCapture(event.pointerId); resizePane(kind, event.clientX); }}
      onPointerMove={(event) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) resizePane(kind, event.clientX); }}
      onKeyDown={(event) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const change = event.key === 'ArrowLeft' ? -10 : 10;
        if (kind === 'outline') setOutlineWidth((width) => Math.max(90, Math.min(300, width + change)));
        else setEditorRatio((ratio) => Math.max(15, Math.min(85, ratio + change / 5)));
      }} />;
  }

  const saveAction = useRef(saveProject);
  useEffect(() => { saveAction.current = saveProject; });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        void saveAction.current();
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, []);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="app-title">
          <span className="app-mark">RTU</span>
          <div><h1>Thesis editor</h1>{project && <span className="project-name" title={project.path}>{fileName(project.path)}{dirty && ' • Unsaved'}</span>}</div>
        </div>
        <div className="project-actions">
          <button onClick={() => void projectAction('create')} disabled={busy || building}>New</button>
          <button onClick={() => void projectAction('open')} disabled={busy || building}>Open</button>
          <button onClick={() => void saveProject()} disabled={!dirty || busy}>Save</button>
          <button onClick={() => setShowSetup(!showSetup)} aria-expanded={showSetup}>Toolchain</button>
        </div>
      </header>

      {showSetup && <section className="setup-panel" aria-label="Toolchain setup">
        <p>Install Python with the packages in <code>requirements.txt</code> plus the tools for your renderer. LaTeX uses XeLaTeX, latexmk, and Biber. Typst uses Typst and Pandoc.</p>
        <ul>{toolStatus.map((tool) => <li key={tool.name} className={tool.ok ? '' : 'error'}>{tool.name} · {tool.message}</li>)}</ul>
        <div className="setup-fields">
          <label>Python executable<input value={python} onChange={(event) => setPython(event.target.value)} placeholder="Auto-detect" disabled={!toolchainLoaded || busy} /></label>
          <button disabled={!toolchainLoaded || busy} onClick={() => void browseToolchain(false)}>Browse</button>
          <label>TeX binary directory<input value={texBin} onChange={(event) => setTexBin(event.target.value)} placeholder="Auto-detect" disabled={!toolchainLoaded || busy} /></label>
          <button disabled={!toolchainLoaded || busy} onClick={() => void browseToolchain(true)}>Browse</button>
          <button onClick={() => void applyToolchain()} disabled={!toolchainLoaded || building || busy}>Apply and check</button>
        </div>
      </section>}

      {!project ? <main className="welcome">
        <h2>Start a thesis</h2>
        <p>Open your thesis YAML or create a project from the RTU starter.</p>
        <div><button className="primary" onClick={() => void projectAction('create')} disabled={busy}>New project</button>
          <button onClick={() => void projectAction('open')} disabled={busy}>Open YAML</button></div>
      </main> : <main className="workspace" ref={workspaceRef} style={{ gridTemplateColumns: `minmax(90px, ${outlineWidth}px) 6px minmax(180px, ${editorRatio}fr) 6px minmax(180px, ${100 - editorRatio}fr)` }}>
        <aside className="outline" aria-label="Thesis outline">
          <h2>Outline</h2>
          {outline.map((entry) => <button key={entry.destination} style={{ paddingInlineStart: 10 + entry.depth * 13 }} title={entry.title} disabled={!outlineCurrent} onClick={() => goTo(entry.line)}>{entry.title}</button>)}
        </aside>

        {divider('outline')}

        <section className="source-pane" aria-label="Source editor">
          <div className="editor-tabs" role="group" aria-label="Open documents">
            <button aria-pressed={tab === 'yaml' && !visual} onClick={() => { setVisual(false); setTab('yaml'); setJump(null); }}>{fileName(project.path)}</button>
            <button aria-pressed={visual} onClick={() => { setVisual(!visual); setTab('yaml'); }} title="Edit headings and paragraphs visually">Visual writing</button>
            <button aria-pressed={tab === 'bib'} onClick={() => { setVisual(false); setTab('bib'); setJump(null); }} title={project.bibPath}>{fileName(project.bibPath)}</button>
            <button aria-pressed={tab === 'schema'} onClick={() => { setVisual(false); setTab('schema'); setJump(null); }} title="Read-only thesis schema">Schema</button>
            <label className="screen-reader-option"><input type="checkbox" checked={screenReader} onChange={(event) => setScreenReader(event.target.checked)} /> Screen reader</label>
            <button onClick={() => void addFigure()} disabled={busy || visual} title="Insert an image in the current content section">Add image</button>
            <button onClick={addTable} disabled={busy || visual} title="Create a table in the current content section">Add table</button>
            <button onClick={() => void editTable()} disabled={busy || visual} title="Edit a table at the cursor">Edit table</button>
          </div>
          {visual && tab === 'yaml' ? <div className="visual-editor">
            <p>Edit headings and paragraphs here. Use **bold** or *italic*, also in YAML. Other blocks remain in YAML.</p>
            {visualEntries === null ? <p>Fix YAML syntax in the source editor to use visual writing.</p> : visualEntries.map((field) => <div className="visual-field" key={field.id}><label>{field.label}
              {field.multiline ? <textarea value={field.value} disabled={busy} onChange={(event) => edit('yaml', replaceVisualField(draft.yaml, field, event.target.value))} /> : <input value={field.value} disabled={busy} onChange={(event) => edit('yaml', replaceVisualField(draft.yaml, field, event.target.value))} />}
            </label>{field.multiline && <><button type="button" disabled={busy} onMouseDown={(event) => event.preventDefault()} onClick={(event) => formatText(field, event.currentTarget.parentElement?.querySelector('textarea') ?? null, '**')}><strong>Bold</strong></button> <button type="button" disabled={busy} onMouseDown={(event) => event.preventDefault()} onClick={(event) => formatText(field, event.currentTarget.parentElement?.querySelector('textarea') ?? null, '*')}><em>Italic</em></button></>}</div>)}
          </div> : <Suspense fallback={<div className="editor-host">Loading editor…</div>}>
            <Editor key={project.sessionId} snapshot={draft} tab={tab} diagnostics={diagnostics} jump={jump} figureInsert={figureInsert} onFigureInserted={() => setFigureInsert(null)} tableInsert={tableInsert} onTableInserted={() => setTableInsert(null)} onCursorLine={setCursorLine} onChange={edit} readOnly={busy || tableRows !== null} screenReader={screenReader} />
          </Suspense>}
          <section className="problems" aria-label="Problems">
            <div className="problems-header"><h2>Problems</h2><span>{validating ? 'Checking…' : `${diagnostics.length} reported`}</span></div>
            {diagnostics.length === 0 && !validating && <p>No build or validation issues reported.</p>}
            {diagnostics.map((diagnostic, index) => {
              const location = diagnosticLocation(diagnostic);
              const summary = <><strong>{diagnostic.severity}</strong> {diagnostic.message}
                {(diagnostic.path || diagnostic.rule) && <small>{[diagnostic.path, diagnostic.rule].filter(Boolean).join(' · ')}</small>}</>;
              return <div key={index} className={`diagnostic ${diagnostic.severity.toLowerCase()}`}>
                {location ? <button onClick={() => goTo(location.line, location.column)}>{summary}</button> : summary}
              </div>;
            })}
          </section>
        </section>

        {divider('editor')}

        <section className="preview-pane" aria-label="Preview and export">
          <div className="build-toolbar">
            <label>Renderer <select value={renderer} disabled={busy || building} onChange={(event) => {
              const next = event.target.value as Renderer;
              currentRenderer.current = next;
              setRenderer(next);
              if (next === 'latex') void invoke('stop_typst_watch', { sessionId: project.sessionId });
              publishDraft(latest.current);
            }}>
              <option value="latex">LaTeX</option>
              <option value="typst">Typst</option>
            </select></label>
            <label><input type="checkbox" checked={autoPreview} onChange={(event) => {
              setAutoPreview(event.target.checked);
              if (!event.target.checked && pending.current) {
                if (builtOrQueued.current === pending.current.revision) builtOrQueued.current = null;
                pending.current = null;
              }
            }} /> Auto-preview</label>
            <label><input type="checkbox" checked={followCursor}
              onChange={(event) => setFollowCursor(event.target.checked)} /> Follow cursor</label>
            <button onClick={() => void enableCompilation(true)} disabled={busy || building}>{building ? 'Building…' : 'Build now'}</button>
            {!trusted && <button onClick={() => void enableCompilation(false)} disabled={busy}>Enable compilation</button>}
            <button onClick={() => void exportProject(false)} disabled={busy || building}>Export PDF</button>
            <button onClick={() => void exportProject(true)} disabled={busy || building}>Export ORTUS</button>
          </div>
          <Suspense fallback={<p>Loading preview…</p>}>
            <PdfPreview key={project.sessionId} sessionId={project.sessionId} followDestination={followDestination}
              revision={preview?.revision ?? null}
              stale={preview !== null && (preview.draftRevision !== draft.revision || preview.revision !== lastPreviewRequest)} />
          </Suspense>
        </section>
      </main>}

      {tableRows && <div className="dialog-backdrop"><section className="table-dialog" role="dialog" aria-modal="true" aria-labelledby="table-title">
        <h2 id="table-title">{editingTable ? 'Edit table' : 'Create table'}</h2>
        <label>Caption <input value={tableCaption} disabled={!!editingTable} onChange={(event) => setTableCaption(event.target.value)} /></label>
        <p>{editingTable?.kind === 'inline' ? 'First row contains headings. Existing column formatting is preserved; edit YAML to add or remove columns.' : 'First row contains column headings. The thesis reads table data from the project CSV.'}</p>
        {tableError && <p role="alert">{tableError}</p>}
        <div className="table-grid"><table><tbody>{tableRows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, columnIndex) => <td key={columnIndex}>
          <input aria-label={`${rowIndex === 0 ? 'Heading' : `Row ${rowIndex}`} column ${columnIndex + 1}`} value={cell} onChange={(event) => {
            const value = event.target.value;
            setTableRows((current) => current && current.map((cells, r) => cells.map((item, c) => r === rowIndex && c === columnIndex ? value : item)));
          }} />
        </td>)}</tr>)}</tbody></table></div>
        <div className="table-actions">
          <button onClick={() => setTableRows([...tableRows, tableRows[0].map(() => '')])}>Add row</button>
          <button onClick={() => setTableRows(tableRows.map((row) => [...row, '']))} disabled={editingTable?.kind === 'inline'}>Add column</button>
          <button onClick={() => setTableRows(tableRows.slice(0, -1))} disabled={tableRows.length <= 1}>Remove last row</button>
          <button onClick={() => setTableRows(tableRows.map((row) => row.slice(0, -1)))} disabled={tableRows[0].length <= 1 || editingTable?.kind === 'inline'}>Remove last column</button>
          <button onClick={() => setTableRows(null)} disabled={savingTable}>Cancel</button>
          <button className="primary" onClick={() => void insertTable()} disabled={savingTable}>Insert table</button>
        </div>
      </section></div>}

      <footer className="status-bar" role="status">{message || (project && !trusted ? 'Enable compilation to build a preview.' : '')}</footer>
    </div>
  );
}
