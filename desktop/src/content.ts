import { isMap, isScalar, isSeq, LineCounter, parseDocument } from 'yaml';

/** Find the content list containing the editor cursor, including its header. */
export function contentHeader(source: string, cursorLine: number): number | null {
  const lines = new LineCounter();
  const document = parseDocument(source, { lineCounter: lines, version: '1.1' });
  if (document.errors.length) return null;
  let match: { line: number; depth: number } | null = null;

  function visit(node: unknown, depth: number) {
    if (isMap(node)) {
      for (const pair of node.items) {
        if (isScalar(pair.key) && pair.key.value === 'content' && pair.key.range && isSeq(pair.value) && pair.value.range) {
          const first = lines.linePos(pair.key.range[0]).line;
          const end = lines.linePos(Math.max(pair.key.range[0], pair.value.range[1] - 1)).line;
          const header = source.split(/\r?\n/)[first - 1] ?? '';
          if (cursorLine >= first && cursorLine <= end && /^\s*content:\s*(?:\[\]\s*)?(?:#.*)?$/.test(header) && (!match || depth > match.depth)) {
            match = { line: first, depth };
          }
        }
        visit(pair.value, depth + 1);
      }
    } else if (isSeq(node)) {
      for (const item of node.items) visit(item, depth + 1);
    }
  }
  visit(document.contents, 0);
  return match && (match as { line: number }).line;
}

export type EditableTable = { kind: 'csv'; csv: string; caption: string } | { kind: 'inline'; caption: string; rows: string[][]; titles: { start: number; end: number }[]; rowRange: { start: number; end: number } };

export function tableAtLine(source: string, cursorLine: number): EditableTable | null {
  const lines = new LineCounter();
  const document = parseDocument(source, { lineCounter: lines, version: '1.1' });
  if (document.errors.length) return null;
  let found: EditableTable | null = null;
  function visit(node: unknown) {
    if (isMap(node)) {
      const csv = node.get('csv');
      const caption = node.get('caption');
      if (node.get('type') === 'table' && typeof caption === 'string' && node.range) {
        const first = lines.linePos(node.range[0]).line;
        const last = lines.linePos(Math.max(node.range[0], node.range[1] - 1)).line;
        if (cursorLine >= first && cursorLine <= last) {
          if (typeof csv === 'string') found = { kind: 'csv', csv, caption };
          else {
            const columns = node.get('columns', true), rows = node.get('rows', true);
            if (isSeq(columns) && isSeq(rows) && rows.range) {
              const titles = columns.items.map((column) => isMap(column) ? column.get('title', true) : null);
              const rawRows = rows.toJSON();
              if (titles.every((title) => isScalar(title) && typeof title.value === 'string' && title.range) &&
                  Array.isArray(rawRows) && rawRows.every((row) => Array.isArray(row) && row.length === titles.length && row.every((cell) => ['string', 'number', 'boolean'].includes(typeof cell))) &&
                  !/(^|\s)#/.test(source.slice(rows.range[0], rows.range[1]))) {
                found = { kind: 'inline', caption, rows: [titles.map((title) => String((title as { value: unknown }).value)), ...rawRows.map((row) => row.map(String))],
                  titles: titles.map((title) => ({ start: title!.range![0], end: title!.range![1] })), rowRange: { start: rows.range[0], end: rows.range[1] } };
              }
            }
          }
        }
      }
      for (const pair of node.items) visit(pair.value);
    } else if (isSeq(node)) {
      for (const item of node.items) visit(item);
    }
  }
  visit(document.contents);
  return found;
}

export function updateInlineTable(source: string, table: Extract<EditableTable, { kind: 'inline' }>, rows: string[][]): string {
  const edits = table.titles.map((range, index) => ({ ...range, value: JSON.stringify(rows[0][index]) }));
  const previous = source.slice(table.rowRange.start, table.rowRange.end);
  const trailing = previous.endsWith('\r\n') ? '\r\n' : previous.endsWith('\n') ? '\n' : '';
  edits.push({ ...table.rowRange, value: JSON.stringify(rows.slice(1)) + trailing });
  for (const edit of edits.sort((a, b) => b.start - a.start)) source = source.slice(0, edit.start) + edit.value + source.slice(edit.end);
  return source;
}

export function diagnosticLine(outline: { destination: string; line: number }[], message: string): number | null {
  const where = message.split(':', 1)[0];
  const chapter = /^chapter\s+(\d+(?:\.\d+)*)/.exec(where);
  const destination = chapter ? `chapters-${chapter[1].split('.').map((part) => Number(part) - 1).join('-')}` :
    ({ introduction: 'introduction', conclusions: 'conclusions', annotation: 'annotation', abstract: 'abstract', abbreviations: 'abbreviations', bibliography: 'meta' } as Record<string, string>)[where];
  return destination ? outline.find((item) => item.destination === destination)?.line ?? null : null;
}
