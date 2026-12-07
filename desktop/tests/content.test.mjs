import assert from 'node:assert/strict';
import test from 'node:test';
import { contentHeader, diagnosticLine, tableAtLine, updateInlineTable } from '../src/content.ts';
import { formatCsv, parseCsv } from '../src/csv.ts';
import { visualFields, replaceVisualField } from '../src/visual.ts';
import { readRecovery, writeRecovery, clearRecovery } from '../src/recovery.ts';
import { parse } from 'yaml';

test('finds the content section containing the cursor', () => {
  const source = 'chapters:\n  - title: T\n    content:\n      - first\n      - type: p\n        text: hello\n    sections:\n      - title: Sub\n        content:\n          - nested\n';
  assert.equal(contentHeader(source, 1), null);
  assert.equal(contentHeader(source, 3), 3);
  assert.equal(contentHeader(source, 6), 3);
  assert.equal(contentHeader(source, 10), 9);
});

test('locates a CSV table and preserves commas, quotes and line breaks', () => {
  const source = 'content:\n  - type: table\n    id: a\n    caption: Test\n    csv: tables/a.csv\n';
  assert.deepEqual(tableAtLine(source, 4), { kind: 'csv', csv: 'tables/a.csv', caption: 'Test' });
  const rows = [['Heading', 'Other'], ['one, two', '"quote"\nline']];
  assert.deepEqual(parseCsv(formatCsv(rows)), rows);
  assert.throws(() => parseCsv('a,b\n1\n'));
});

test('visual writing preserves other YAML and paragraph boundaries', () => {
  const source = 'chapters:\n  - title: First # keep\n    content:\n      - >-\n        First paragraph.\n      - Second paragraph\n';
  const fields = visualFields(source);
  const paragraph = fields.find((field) => field.value === 'First paragraph.');
  const result = replaceVisualField(source, paragraph, 'Bold **text**');
  assert.equal(parse(result).chapters[0].content[0], 'Bold **text**');
  assert.equal(parse(result).chapters[0].content[1], 'Second paragraph');
  assert.match(result, /# keep/);
});

test('edits inline table cells while preserving column formatting', () => {
  const source = 'content:\n  - type: table\n    id: t\n    caption: hi\n    columns:\n      - {title: Hello, align: c}\n      - {title: Two, width: 0.4}\n    rows:\n      - [a, b]\n  - next\n';
  const table = tableAtLine(source, 6);
  assert.equal(table.kind, 'inline');
  const data = parse(updateInlineTable(source, table, [['New', 'Two'], ['x', 'y']]));
  assert.equal(data.content[0].columns[0].align, 'c');
  assert.equal(data.content[0].columns[1].width, 0.4);
  assert.deepEqual(data.content[0].rows, [['x', 'y']]);
  assert.equal(data.content[1], 'next');
});

test('recovery copies remain separate per project and can be removed', () => {
  const data = new Map();
  const store = { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => data.set(key, value), removeItem: (key) => data.delete(key) };
  const draft = { yaml: 'unsaved', bib: '', savedYaml: 'saved', savedBib: '' };
  writeRecovery(store, '/first/thesis.yaml', draft);
  assert.deepEqual(readRecovery(store, '/first/thesis.yaml'), draft);
  assert.equal(readRecovery(store, '/other/thesis.yaml'), null);
  clearRecovery(store, '/first/thesis.yaml');
  assert.equal(readRecovery(store, '/first/thesis.yaml'), null);
});

test('links section warnings but does not invent locations for PDF-wide warnings', () => {
  const outline = [{ destination: 'chapters-1-0', line: 42 }, { destination: 'introduction', line: 7 }];
  assert.equal(diagnosticLine(outline, "chapter 2.1: subsection is short"), 42);
  assert.equal(diagnosticLine(outline, 'introduction: missing aim'), 7);
  assert.equal(diagnosticLine(outline, 'length: 11 pages'), null);
  assert.equal(diagnosticLine(outline, 'layout: overfull box'), null);
});

test('finds an empty content list and rejects invalid YAML', () => {
  assert.equal(contentHeader('introduction:\n  content: []\n', 2), 2);
  assert.equal(contentHeader('content: [\n', 1), null);
});
