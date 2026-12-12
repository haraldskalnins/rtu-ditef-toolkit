import { invoke } from '@tauri-apps/api/core';

export interface Project {
  sessionId: number;
  path: string;
  bibPath: string;
  yaml: string;
  bib: string;
}

export type Snapshot = Pick<Project, 'yaml' | 'bib'>;

export interface Diagnostic {
  phase: string;
  severity: string;
  message: string;
  rule?: string;
  path?: string;
  line?: number;
  column?: number;
}

export type Renderer = 'latex' | 'typst';

export interface EngineResult {
  revision: number;
  diagnostics: Diagnostic[];
  pdf: boolean;
}

export interface ToolStatus {
  name: string;
  ok: boolean;
  message: string;
}

export function runEngine(
  snapshot: Snapshot,
  sessionId: number,
  revision: number,
  mode: 'validate' | 'preview' | 'export',
  trusted: boolean,
  packageOrtus?: boolean,
  renderer?: Renderer,
) {
  return invoke<EngineResult>('run_engine', {
    yaml: snapshot.yaml, bib: snapshot.bib, sessionId, revision, mode, trusted, packageOrtus, renderer,
  });
}

export function hasErrors(diagnostics: Diagnostic[]) {
  return diagnostics.some((diagnostic) => diagnostic.severity.toLowerCase() === 'error');
}
