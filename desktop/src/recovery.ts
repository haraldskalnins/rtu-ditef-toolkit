import type { Snapshot } from './engine';

const prefix = 'thesis-recovery-v1:';
export type Recovery = Snapshot & { savedYaml: string; savedBib: string };

export function readRecovery(storage: Storage, path: string): Recovery | null {
  const raw = storage.getItem(prefix + path);
  if (!raw) return null;
  try {
    const data: unknown = JSON.parse(raw);
    if (data && typeof data === 'object' && ['yaml', 'bib', 'savedYaml', 'savedBib'].every((key) => typeof (data as Record<string, unknown>)[key] === 'string')) return data as Recovery;
  } catch { /* Leave invalid recovery data untouched. */ }
  return null;
}

export function writeRecovery(storage: Storage, path: string, value: Recovery): void {
  storage.setItem(prefix + path, JSON.stringify(value));
}

export function clearRecovery(storage: Storage, path: string): void {
  storage.removeItem(prefix + path);
}
