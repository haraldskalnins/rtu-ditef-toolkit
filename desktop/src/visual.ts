import { isMap, isScalar, isSeq, parseDocument } from 'yaml';

export type VisualField = { id: string; label: string; value: string; start: number; end: number; multiline: boolean };

/** Locate editable scalar values without reserializing the rest of the YAML document. */
export function visualFields(source: string): VisualField[] | null {
  const doc = parseDocument(source, { version: '1.1' });
  if (doc.errors.length || !isMap(doc.contents)) return null;
  const fields: VisualField[] = [];
  function add(node: unknown, id: string, label: string, multiline: boolean) {
    if (isScalar(node) && typeof node.value === 'string' && node.range) {
      fields.push({ id, label, value: node.value, start: node.range[0], end: node.range[1], multiline });
    }
  }
  function section(node: unknown, id: string, label: string) {
    if (!isMap(node)) return;
    add(node.get('title', true), `${id}.title`, `${label} title`, false);
    const content = node.get('content', true);
    if (isSeq(content)) content.items.forEach((item, index) => {
      if (isScalar(item)) add(item, `${id}.p${index}`, `${label} paragraph ${index + 1}`, true);
      else if (isMap(item) && item.get('type') === 'p') add(item.get('text', true), `${id}.p${index}`, `${label} paragraph ${index + 1}`, true);
    });
    const children = node.get('sections', true);
    if (isSeq(children)) children.items.forEach((child, index) => section(child, `${id}.s${index}`, `Section ${index + 1}`));
  }
  for (const key of ['introduction', 'conclusions']) section(doc.contents.get(key, true), key, key === 'introduction' ? 'Introduction' : 'Conclusions');
  for (const key of ['chapters', 'appendices']) {
    const list = doc.contents.get(key, true);
    if (isSeq(list)) list.items.forEach((item, index) => section(item, `${key}.${index}`, `${key === 'chapters' ? 'Chapter' : 'Appendix'} ${index + 1}`));
  }
  return fields;
}

export function replaceVisualField(source: string, field: VisualField, value: string): string {
  const original = source.slice(field.start, field.end);
  const trailing = original.endsWith('\r\n') ? '\r\n' : original.endsWith('\n') ? '\n' : '';
  const blockComment = /^[>|][+-]?\s+(#[^\r\n]*)/.exec(original)?.[1];
  return source.slice(0, field.start) + JSON.stringify(value) + (blockComment ? ` ${blockComment}` : '') + trailing + source.slice(field.end);
}
