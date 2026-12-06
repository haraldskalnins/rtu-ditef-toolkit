import { isMap, isScalar, isSeq, LineCounter, parseDocument } from 'yaml';

export interface OutlineEntry {
  title: string;
  line: number;
  depth: number;
}

export function getOutline(source: string): OutlineEntry[] {
  const lineCounter = new LineCounter();
  const document = parseDocument(source, { lineCounter });
  const result: OutlineEntry[] = [];

  function sections(value: unknown, depth: number) {
    if (!isSeq(value) || depth > 3) return;
    for (const item of value.items) {
      if (!isMap(item)) continue;
      const title = item.get('title', true);
      if (isScalar(title) && typeof title.value === 'string' && title.range) {
        result.push({ title: title.value, line: lineCounter.linePos(title.range[0]).line, depth });
      }
      sections(item.get('sections', true), depth + 1);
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
      sections(item.value, 0);
    } else {
      const title = labels.get(name);
      if (title) result.push({ title, line: lineCounter.linePos(item.key.range[0]).line, depth: 0 });
      if (name === 'appendices' || name === 'drawings') sections(item.value, 1);
    }
  }
  return result;
}
