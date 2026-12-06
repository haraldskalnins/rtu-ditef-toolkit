import { lazy, Suspense, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { ask, open, save } from '@tauri-apps/plugin-dialog';
import type { Jump } from './Editor';
import { getOutline } from './outline';
import { hasErrors, runEngine, type Diagnostic, type Project, type Snapshot, type ToolStatus } from './engine';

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
  const [toolchainLoaded, setToolchainLoaded] = useState(false);
  const [setupVersion, setSetupVersion] = useState(0);
  const revision = useRef(0);
  const latest = useRef(emptyDraft);
  const pending = useRef<Draft | null>(null);
  const buildingRef = useRef(false);
  const busyRef = useRef(false);
  const dirtyRef = useRef(false);
  const confirmingClose = useRef(false);
  const validatingRef = useRef(false);
  const pendingValidation = useRef<(() => Promise<void>) | null>(null);
  const builtOrQueued = useRef<number | null>(null);
  const compileDiagnosticsRevision = useRef<number | null>(null);

  const dirty = project !== null && (project.yaml !== draft.yaml || project.bib !== draft.bib);
  const deferredYaml = useDeferredValue(draft.yaml);
  const outline = useMemo(() => getOutline(deferredYaml), [deferredYaml]);
  const outlineCurrent = deferredYaml === draft.yaml;

  const activeSection = outlineCurrent && outline.filter((entry) => entry.firstLine <= cursorLine && cursorLine <= entry.lastLine).at(-1);
  const followDestination = followCursor && tab === 'yaml' && activeSection &&
    preview?.outline.some((entry) => entry.destination === activeSection.destination && entry.title === activeSection.title)
    ? `rtu-follow-${activeSection.destination}` : null;

  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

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
          const result = await runEngine(job, job.sessionId, buildRevision, 'preview', true);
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
    const eligibleAt = performance.now() + 1200;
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
    const validationTimer = setTimeout(() => { void queueValidation(validate); }, 400);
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

  async function projectAction(action: 'open' | 'create') {
    if (busyRef.current || buildingRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      if (dirtyRef.current && !await ask('Discard unsaved changes and switch projects?', { title: 'Unsaved changes', kind: 'warning' })) return;
      const path = await open(action === 'create'
        ? { title: 'Choose a folder for the thesis files', directory: true }
        : { title: 'Open a thesis YAML file', filters: [{ name: 'YAML thesis', extensions: ['yaml', 'yml'] }] });
      if (typeof path !== 'string') return;
      const loaded = await invoke<Project>(action === 'create' ? 'create_project' : 'open_project', { path });
      setProject(loaded);
      setPreview(null);
      setLastPreviewRequest(null);
      setCursorLine(1);
      setTrusted(false);
      setDiagnostics([]);
      setJump(null);
      setTab('yaml');
      setMessage('');
      dirtyRef.current = false;
      publishDraft({ yaml: loaded.yaml, bib: loaded.bib }, loaded.sessionId);
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function saveDraft(snapshot: Draft): Promise<Project | null> {
    const args = { yaml: snapshot.yaml, bib: snapshot.bib, sessionId: snapshot.sessionId };
    let saved: Project;
    try {
      saved = await invoke<Project>('save_project', args);
    } catch (error) {
      const detail = errorText(error);
      if (!/EXTERNAL_CHANGE|changed on disk|modified outside/i.test(detail)) throw error;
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

  async function trustProject() {
    if (trusted) return true;
    const allowed = await ask('This project can contain raw LaTeX. Compile only files you trust. Enable compilation for this session?', {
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
      const result = await runEngine({ yaml: saved.yaml, bib: saved.bib }, saved.sessionId, exportRevision, 'export', true, packageOrtus);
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
    setJump({ line, column });
    setTab('yaml');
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
        <p>Install Python with the packages in <code>requirements.txt</code> and a TeX distribution with XeLaTeX, latexmk, and Biber.</p>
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
      </main> : <main className="workspace">
        <aside className="outline" aria-label="Thesis outline">
          <h2>Outline</h2>
          {outline.map((entry) => <button key={entry.destination} style={{ paddingInlineStart: 10 + entry.depth * 13 }} title={entry.title} disabled={!outlineCurrent} onClick={() => goTo(entry.line)}>{entry.title}</button>)}
        </aside>

        <section className="source-pane" aria-label="Source editor">
          <div className="editor-tabs" role="group" aria-label="Open documents">
            <button aria-pressed={tab === 'yaml'} onClick={() => { setTab('yaml'); setJump(null); }}>{fileName(project.path)}</button>
            <button aria-pressed={tab === 'bib'} onClick={() => { setTab('bib'); setJump(null); }} title={project.bibPath}>{fileName(project.bibPath)}</button>
            <button aria-pressed={tab === 'schema'} onClick={() => { setTab('schema'); setJump(null); }} title="Read-only thesis schema">Schema</button>
          </div>
          <Suspense fallback={<div className="editor-host">Loading editor…</div>}>
            <Editor key={project.sessionId} snapshot={draft} tab={tab} diagnostics={diagnostics} jump={jump} onCursorLine={setCursorLine} onChange={edit} readOnly={busy} />
          </Suspense>
          <section className="problems" aria-label="Problems">
            <div className="problems-header"><h2>Problems</h2><span>{validating ? 'Checking…' : `${diagnostics.length} reported`}</span></div>
            {diagnostics.length === 0 && !validating && <p>No build or validation issues reported.</p>}
            {diagnostics.map((diagnostic, index) => {
              const summary = <><strong>{diagnostic.severity}</strong> {diagnostic.message}
                {(diagnostic.path || diagnostic.rule) && <small>{[diagnostic.path, diagnostic.rule].filter(Boolean).join(' · ')}</small>}</>;
              return <div key={index} className={`diagnostic ${diagnostic.severity.toLowerCase()}`}>
                {diagnostic.line ? <button onClick={() => goTo(diagnostic.line!, diagnostic.column)}>{summary}</button> : summary}
              </div>;
            })}
          </section>
        </section>

        <section className="preview-pane" aria-label="Preview and export">
          <div className="build-toolbar">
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

      <footer className="status-bar" role="status">{message || (project && !trusted ? 'Enable compilation to build a preview.' : '')}</footer>
    </div>
  );
}
