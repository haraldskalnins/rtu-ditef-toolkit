export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], cell = '', quoted = false, closed = false;
  text = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') { quoted = false; closed = true; }
      else cell += c;
    } else if (c === '"' && !cell && !closed) quoted = true;
    else if (c === ',') { row.push(cell); cell = ''; closed = false; }
    else if (c === '\r' || c === '\n') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(cell); rows.push(row); row = []; cell = ''; closed = false;
    } else if (closed || c === '"') throw new Error('Invalid CSV quoting.');
    else cell += c;
  }
  if (quoted) throw new Error('Unclosed quote in CSV.');
  if (cell || row.length || closed) { row.push(cell); rows.push(row); }
  if (!rows.length || !rows[0].length || rows[0].some((v) => !v.trim()) || rows.some((r) => r.length !== rows[0].length)) {
    throw new Error('CSV needs headings and equal numbers of cells in every row.');
  }
  return rows;
}

export function formatCsv(rows: string[][]): string {
  return rows.map((row) => row.map((cell) => `"${cell.replace(/"/g, '""')}"`).join(',')).join('\r\n') + '\r\n';
}
