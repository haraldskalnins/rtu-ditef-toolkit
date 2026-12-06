import { useEffect, useRef } from 'react';
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js';
import 'monaco-editor/esm/vs/editor/edcore.main.js';
import 'monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution.js';
import { configureMonacoYaml } from 'monaco-yaml';
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker';
import YamlWorker from './yaml.worker?worker';
import schema from '../../thesis.schema.json';
import type { Diagnostic, Snapshot } from './engine';

type EditableDocument = 'yaml' | 'bib';
type DocumentName = EditableDocument | 'schema';
export type Jump = { line: number; column: number };
const fullText = (model: monaco.editor.ITextModel) =>
  model.getValue(monaco.editor.EndOfLinePreference.TextDefined, true);

self.MonacoEnvironment = {
  getWorker: (_moduleId, label) => label === 'yaml' ? new YamlWorker() : new EditorWorker(),
};

configureMonacoYaml(monaco, {
  yamlVersion: '1.1',
  enableSchemaRequest: false,
  format: { enable: false },
  schemas: [{ uri: 'rtu://schema/thesis.schema.json', fileMatch: ['**/thesis.yaml'], schema }],
});

monaco.languages.register({ id: 'bibtex' });
monaco.languages.setMonarchTokensProvider('bibtex', {
  tokenizer: {
    root: [
      [/%.*$/, 'comment'],
      [/@[A-Za-z]+/, 'keyword'],
      [/\b[\w-]+(?=\s*=)/, 'attribute.name'],
      [/"[^"]*"/, 'string'],
      [/[{}=,]/, 'delimiter'],
    ],
  },
});

interface Props {
  snapshot: Snapshot;
  tab: DocumentName;
  diagnostics: Diagnostic[];
  jump: Jump | null;
  readOnly: boolean;
  onCursorLine: (line: number) => void;
  onChange: (tab: EditableDocument, text: string) => void;
}

export default function Editor({ snapshot, tab, diagnostics, jump, readOnly, onChange, onCursorLine }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const instance = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const models = useRef<Record<DocumentName, monaco.editor.ITextModel> | null>(null);
  const change = useRef(onChange);
  const syncing = useRef(false);
  const views = useRef<Partial<Record<DocumentName, monaco.editor.ICodeEditorViewState | null>>>({});
  const currentTab = useRef<DocumentName | null>(null);

  useEffect(() => {
    change.current = onChange;
  }, [onChange]);

  useEffect(() => {
    if (!host.current) return;
    const projectModels = {
      yaml: monaco.editor.createModel('', 'yaml', monaco.Uri.parse('rtu://project/thesis.yaml')),
      bib: monaco.editor.createModel('', 'bibtex', monaco.Uri.parse('rtu://project/references.bib')),
      schema: monaco.editor.createModel(JSON.stringify(schema, null, 2), 'plaintext', monaco.Uri.parse('rtu://schema/reference.json')),
    };
    const editor = monaco.editor.create(host.current, {
      automaticLayout: true,
      wordWrap: 'on',
      tabSize: 2,
      insertSpaces: true,
      ariaLabel: 'Thesis source editor',
      minimap: { enabled: false },
      scrollBeyondLastLine: false,
      padding: { top: 12, bottom: 12 },
      theme: 'vs',
    });
    instance.current = editor;
    models.current = projectModels;
    currentTab.current = null;
    views.current = {};
    const listeners = (['yaml', 'bib'] as const).map((name) =>
      projectModels[name].onDidChangeContent(() => {
        if (!syncing.current) change.current(name, fullText(projectModels[name]));
      }),
    );
    listeners.push(editor.onDidChangeCursorPosition(({ position }) => {
      if (!syncing.current && editor.getModel() === projectModels.yaml) {
        onCursorLine(position.lineNumber);
      }
    }));
    return () => {
      listeners.forEach((listener) => listener.dispose());
      editor.dispose();
      projectModels.yaml.dispose();
      projectModels.bib.dispose();
      projectModels.schema.dispose();
    };
  }, []);

  useEffect(() => { instance.current?.updateOptions({ readOnly: readOnly || tab === 'schema' }); }, [readOnly, tab]);

  useEffect(() => {
    if (!models.current) return;
    syncing.current = true;
    for (const name of ['yaml', 'bib'] as const) {
      const model = models.current[name];
      if (fullText(model) !== snapshot[name]) model.setValue(snapshot[name]);
    }
    syncing.current = false;
  }, [snapshot]);

  useEffect(() => {
    const editor = instance.current;
    const model = models.current?.[tab];
    if (!editor || !model) return;
    if (currentTab.current) views.current[currentTab.current] = editor.saveViewState();
    editor.setModel(model);
    const view = views.current[tab];
    if (view) editor.restoreViewState(view);
    currentTab.current = tab;
    if (tab === 'yaml') onCursorLine(editor.getPosition()?.lineNumber ?? 1);
  }, [tab, onCursorLine]);

  useEffect(() => {
    const model = models.current?.yaml;
    if (!model) return;
    monaco.editor.setModelMarkers(model, 'rtu-validator', diagnostics.flatMap((diagnostic) => {
      if (!diagnostic.line) return [];
      const start = model.validatePosition({ lineNumber: diagnostic.line, column: diagnostic.column || 1 });
      return [{
        message: diagnostic.message,
        severity: diagnostic.severity.toLowerCase() === 'error' ? monaco.MarkerSeverity.Error : monaco.MarkerSeverity.Warning,
        startLineNumber: start.lineNumber,
        startColumn: start.column,
        endLineNumber: start.lineNumber,
        endColumn: model.getLineMaxColumn(start.lineNumber),
        source: diagnostic.phase,
      }];
    }));
  }, [diagnostics]);

  useEffect(() => {
    if (!jump || tab !== 'yaml') return;
    const position = { lineNumber: jump.line, column: jump.column };
    instance.current?.setPosition(position);
    instance.current?.revealPositionInCenter(position);
    instance.current?.focus();
  }, [jump, tab]);

  return <div className="editor-host" ref={host} />;
}
