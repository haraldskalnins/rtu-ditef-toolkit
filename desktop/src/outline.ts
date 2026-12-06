import { isMap, isScalar, isSeq, LineCounter, parseDocument } from 'yaml';

export interface OutlineEntry {
  title: string;
  line: number;
  depth: number;
  firstLine: number;
  lastLine: number;
  destination: string;
}

export function getOutline(source: string): OutlineEntry[] {
  const lineCounter = new LineCounter();
  const document = parseDocument(source, { lineCounter, version: '1.1' });
  const result: OutlineEntry[] = [];

  function entry(title: string, start: number, end: number, titleOffset: number, depth: number, destination: string) {
    result.push({
      title, depth, destination,
      line: lineCounter.linePos(titleOffset).line,
      firstLine: lineCounter.linePos(start).line,
      lastLine: lineCounter.linePos(Math.max(start, end - 1)).line,
    });
  }

  function sections(value: unknown, depth: number, parent: string) {
    if (!isSeq(value) || depth > 2) return;
    for (const [index, item] of value.items.entries()) {
      if (!isMap(item)) continue;
      const destination = `${parent}-${index}`;
      const title = item.get('title', true);
      if (isScalar(title) && typeof title.value === 'string' && title.range) {
        entry(title.value, item.range?.[0] ?? title.range[0], item.range?.[1] ?? title.range[1], title.range[0], depth, destination);
      }
      if (parent.startsWith('chapters')) sections(item.get('sections', true), depth + 1, destination);
    }
  }

  if (!isMap(document.contents)) return result;
  const labels = new Map([
    ['meta', 'Thesis details'], ['annotation', 'Annotation'], ['abstract', 'Abstract'],
    ['abbreviations', 'Abbreviations'], ['introduction', 'Introduction'],
    ['conclusions', 'Conclusions'], ['appendices', 'Appendices'], ['drawings', 'Drawings'],
  ]);

  for (const item of document.contents.items) {
    if (!isScalar(item.key) || typeof item.key.value !== 'string' || !item.key.range) continue;
    const name = item.key.value;
    if (name === 'chapters') {
      sections(item.value, 0, name);
    } else {
      const title = labels.get(name);
      if (title) {
        const start = item.key.range[0];
        const node = item.value;
        const end = (isMap(node) || isSeq(node) || isScalar(node)) ? node.range?.[1] : undefined;
        entry(title, start, end ?? item.key.range[1], start, 0, name);
      }
      if (name === 'appendices' || name === 'drawings') sections(item.value, 1, name);
    }
  }
  return result;
}
