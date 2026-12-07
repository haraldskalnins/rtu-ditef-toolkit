import { useEffect, useRef } from 'react';
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js';
import 'monaco-editor/esm/vs/editor/edcore.main.js';
import 'monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution.js';
import { configureMonacoYaml } from 'monaco-yaml';
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker';
import YamlWorker from './yaml.worker?worker';
import schema from '../../universities/rtu_ditef/thesis.schema.json';
import type { Diagnostic, Snapshot } from './engine';

type EditableDocument = 'yaml' | 'bib';
type DocumentName = EditableDocument | 'schema';
export type Jump = { line: number; column: number };
const fullText = (model: monaco.editor.ITextModel) =>
  model.getValue(monaco.editor.EndOfLinePreference.TextDefined, true);

self.MonacoEnvironment = {
  getWorker: (_moduleId, label) => label === 'yaml' ? new YamlWorker() : new EditorWorker(),
};

const editorSchema = structuredClone(schema);
editorSchema.definitions.block.oneOf.push({
  type: 'object',
  maxProperties: 1,
  minProperties: 1,
  not: { required: ['type'] },
  propertyNames: { not: { enum: ['id', 'text', 'tex', 'file', 'csv', 'caption', 'columns', 'rows', 'items', 'source'] } },
  additionalProperties: { type: ['string', 'number', 'boolean', 'null'] },
} as never);

configureMonacoYaml(monaco, {
  yamlVersion: '1.1',
  enableSchemaRequest: false,
  format: { enable: false },
  schemas: [{ uri: 'rtu://schema/thesis.schema.json', fileMatch: ['**/thesis.yaml'], schema: editorSchema }],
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
  figureInsert: { path: string; id: string; line: number } | null;
  onFigureInserted: () => void;
  tableInsert: { id: string; caption: string; csv: string; line: number } | null;
  onTableInserted: () => void;
  readOnly: boolean;
  screenReader: boolean;
  onCursorLine: (line: number) => void;
  onChange: (tab: EditableDocument, text: string) => void;
}

export default function Editor({ snapshot, tab, diagnostics, jump, figureInsert, onFigureInserted, tableInsert, onTableInserted, readOnly, screenReader, onChange, onCursorLine }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const instance = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const errorLines = useRef<monaco.editor.IEditorDecorationsCollection | null>(null);
  const models = useRef<Record<DocumentName, monaco.editor.ITextModel> | null>(null);
  const change = useRef(onChange);
  const syncing = useRef(false);
  const views = useRef<Partial<Record<DocumentName, monaco.editor.ICodeEditorViewState | null>>>({});
  const currentTab = useRef<DocumentName | null>(null);
  const insertedFigure = useRef<string | null>(null);
  const insertedTable = useRef<string | null>(null);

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
      accessibilitySupport: screenReader ? 'on' : 'off',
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
    errorLines.current = editor.createDecorationsCollection();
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
      errorLines.current = null;
      projectModels.yaml.dispose();
      projectModels.bib.dispose();
      projectModels.schema.dispose();
    };
  }, []);

  useEffect(() => { instance.current?.updateOptions({ readOnly: readOnly || tab === 'schema' }); }, [readOnly, tab]);
  useEffect(() => { instance.current?.updateOptions({ accessibilitySupport: screenReader ? 'on' : 'off' }); }, [screenReader]);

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
    errorLines.current?.set(tab === 'yaml' ? diagnostics.filter((item) => item.line && item.severity.toLowerCase() === 'error').map((item) => {
      const line = model.validatePosition({ lineNumber: item.line!, column: 1 }).lineNumber;
      return { range: new monaco.Range(line, 1, line, 1), options: { isWholeLine: true, className: 'diagnostic-error-line' } };
    }) : []);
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
  }, [diagnostics, tab]);

  useEffect(() => {
    if (!jump || tab !== 'yaml') return;
    const position = { lineNumber: jump.line, column: jump.column };
    instance.current?.setPosition(position);
    instance.current?.revealPositionInCenter(position);
    instance.current?.focus();
  }, [jump, tab]);

  useEffect(() => {
    if (!figureInsert || tab !== 'yaml' || insertedFigure.current === figureInsert.id) return;
    const editor = instance.current;
    const model = models.current?.yaml;
    if (!editor || !model || editor.getModel() !== model) return;
    const line = figureInsert.line;
    const text = model.getLineContent(line);
    const indent = (text.match(/^\s*/) ?? [''])[0] + '  ';
    const insertion = `\n${indent}- type: figure\n${indent}  id: ${figureInsert.id}\n${indent}  file: ${JSON.stringify(figureInsert.path)}\n${indent}  caption: "Attēla nosaukums"`;
    const column = model.getLineMaxColumn(line);
    insertedFigure.current = figureInsert.id;
    editor.executeEdits('insert-figure', [{ range: new monaco.Range(line, 1, line, column), text: text.replace(/\[\](?=\s*(?:#.*)?$)/, '') + insertion }]);
    editor.focus();
    onFigureInserted();
  }, [figureInsert, tab, onFigureInserted]);

  useEffect(() => {
    if (!tableInsert || tab !== 'yaml' || insertedTable.current === tableInsert.id) return;
    const editor = instance.current;
    const model = models.current?.yaml;
    if (!editor || !model || editor.getModel() !== model) return;
    const line = tableInsert.line;
    const text = model.getLineContent(line);
    const indent = (text.match(/^\s*/) ?? [''])[0] + '  ';
    const insertion = `\n${indent}- type: table\n${indent}  id: ${tableInsert.id}\n${indent}  caption: ${JSON.stringify(tableInsert.caption)}\n${indent}  csv: ${JSON.stringify(tableInsert.csv)}`;
    const column = model.getLineMaxColumn(line);
    insertedTable.current = tableInsert.id;
    editor.executeEdits('insert-table', [{ range: new monaco.Range(line, 1, line, column), text: text.replace(/\[\](?=\s*(?:#.*)?$)/, '') + insertion }]);
    editor.focus();
    onTableInserted();
  }, [tableInsert, tab, onTableInserted]);

  return <div className="editor-host" ref={host} />;
}
