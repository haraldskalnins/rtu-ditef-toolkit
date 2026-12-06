import { invoke } from "@tauri-apps/api/core";
import { getDocument, GlobalWorkerOptions } from "pdfjs-dist/legacy/build/pdf.mjs";
import type { PDFDocumentProxy, PDFDocumentLoadingTask, PDFPageProxy, RenderTask } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import { useEffect, useRef, useState } from "react";
import "./pdf-preview.css";

GlobalWorkerOptions.workerSrc = workerUrl;

interface PdfPreviewProps {
  sessionId: number;
  revision: number | null;
  stale: boolean;
  followDestination: string | null;
}

type Focus = { pdf: PDFDocumentProxy; page: number; top: number };
type RenderedPage = { pdf: PDFDocumentProxy; page: number; viewport: ReturnType<PDFPageProxy["getViewport"]> };

function scrollToTarget(container: HTMLDivElement | null, rendered: RenderedPage, focus: Focus) {
  if (rendered.pdf !== focus.pdf || rendered.page !== focus.page) return;
  const [, y] = rendered.viewport.convertToViewportPoint(0, focus.top);
  container?.scrollTo({ top: Math.max(0, y - 32) });
}

export default function PdfPreview({ sessionId, revision, stale, followDestination }: PdfPreviewProps) {
  const [loaded, setLoaded] = useState<{ document: PDFDocumentProxy; revision: number } | null>(null);
  const document = loaded?.document;
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState<number | null>(null);
  const [width, setWidth] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [renderError, setRenderError] = useState("");
  const viewportRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLDivElement>(null);
  const renderedPage = useRef<RenderedPage | null>(null);
  const focus = useRef<Focus | null>(null);
  const navigation = useRef(0);
  const activeLoad = useRef<PDFDocumentLoadingTask | null>(null);

  useEffect(() => {
    const viewport = viewportRef.current!;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(viewport);
    return () => observer.disconnect();
  }, []);

  useEffect(() => () => {
    void activeLoad.current?.destroy().catch(() => undefined);
    activeLoad.current = null;
  }, []);

  useEffect(() => {
    setLoadError("");
    if (revision === null) {
      void activeLoad.current?.destroy().catch(() => undefined);
      activeLoad.current = null;
      pageRef.current?.replaceChildren();
      setLoaded(null);
      setPage(1);
      renderedPage.current = null;
      focus.current = null;
      return;
    }

    let disposed = false;
    let loading: PDFDocumentLoadingTask | undefined;
    let completed = false;
    async function load(requestedRevision: number) {
      try {
        const bytes = await invoke<ArrayBuffer>("read_pdf", { sessionId, revision: requestedRevision });
        if (disposed) return;
        loading = getDocument({ data: new Uint8Array(bytes) });
        const next = await loading.promise;
        if (disposed) return;
        completed = true;
        const previous = activeLoad.current;
        activeLoad.current = loading;
        setLoaded({ document: next, revision: requestedRevision });
        setPage((current) => Math.min(current, next.numPages));
        void previous?.destroy().catch(() => undefined);
      } catch (error) {
        if (!disposed) setLoadError(String(error));
      }
    }
    void load(revision);
    return () => {
      disposed = true;
      if (!completed) void loading?.destroy().catch(() => undefined);
    };
  }, [sessionId, revision]);

  useEffect(() => {
    focus.current = null;
    if (!document || !followDestination || loaded?.revision !== revision) return;
    const request = ++navigation.current;
    let disposed = false;
    async function follow(pdf: PDFDocumentProxy, name: string) {
      const destination = await pdf.getDestination(name);
      if (!destination || disposed) return;
      const [reference, kind, , top] = destination;
      const index = typeof reference === "number" ? reference : await pdf.getPageIndex(reference);
      if (disposed || navigation.current !== request || index < 0 || index >= pdf.numPages) return;
      if (kind.name === "XYZ" && typeof top === "number") {
        focus.current = { pdf, page: index + 1, top };
        const rendered = renderedPage.current;
        if (rendered) scrollToTarget(viewportRef.current, rendered, focus.current);
      }
      setPage(index + 1);
    }
    void follow(document, followDestination).catch(() => undefined);
    return () => { disposed = true; };
  }, [document, followDestination, loaded?.revision, revision]);

  useEffect(() => {
    setRenderError("");
    if (!document || !width) return;

    let disposed = false;
    let rendering: RenderTask | undefined;
    async function render(pdf: PDFDocumentProxy) {
      try {
        const pdfPage = await pdf.getPage(page);
        if (disposed) return;
        const original = pdfPage.getViewport({ scale: 1 });
        const viewport = pdfPage.getViewport({ scale: zoom ?? width / original.width });
        const canvas = window.document.createElement("canvas");
        const context = canvas.getContext("2d");
        if (!context) throw new Error("Cannot create a PDF drawing context.");
        const density = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.ceil(viewport.width * density);
        canvas.height = Math.ceil(viewport.height * density);
        canvas.style.width = `${viewport.width}px`;
        canvas.style.height = `${viewport.height}px`;
        canvas.setAttribute("role", "img");
        canvas.setAttribute("aria-label", `PDF page ${page}`);
        rendering = pdfPage.render({
          canvasContext: context,
          canvas,
          viewport,
          transform: [density, 0, 0, density, 0, 0],
        });
        await rendering.promise;
        if (disposed) return;
        pageRef.current?.replaceChildren(canvas);
        const rendered = { pdf, page, viewport };
        if (focus.current?.pdf === pdf && focus.current.page === page) {
          scrollToTarget(viewportRef.current, rendered, focus.current);
        } else if (renderedPage.current?.page !== page) {
          viewportRef.current?.scrollTo({ top: 0 });
        }
        renderedPage.current = rendered;
      } catch (error) {
        if (!disposed) setRenderError(String(error));
      }
    }
    void render(document);
    return () => {
      disposed = true;
      rendering?.cancel();
    };
  }, [document, page, width, zoom]);

  function showPage(offset: number) {
    navigation.current += 1;
    focus.current = null;
    if (document) setPage((current) => Math.min(document.numPages, Math.max(1, current + offset)));
  }

  const error = loadError || renderError;
  return (
    <section className="pdf-preview" aria-label="PDF preview">
      <div className="pdf-preview__controls">
        <button type="button" disabled={!document || page === 1}
          aria-label="Previous PDF page" onClick={() => showPage(-1)}>Previous</button>
        <output aria-live="polite">{document ? `${page} / ${document.numPages}` : "—"}</output>
        <button type="button" disabled={!document || page >= document.numPages}
          aria-label="Next PDF page" onClick={() => showPage(1)}>Next</button>
        <select aria-label="PDF zoom" value={zoom ?? "fit"}
          onChange={(event) => setZoom(event.target.value === "fit" ? null : Number(event.target.value))}>
          <option value="fit">Fit width</option>
          <option value={0.75}>75%</option>
          <option value={1}>100%</option>
          <option value={1.25}>125%</option>
          <option value={1.5}>150%</option>
          <option value={2}>200%</option>
        </select>
        {(stale || loaded?.revision !== revision) && document && <span role="status">Preview out of date</span>}
      </div>
      {error && <p className="pdf-preview__error" role="alert">{error}</p>}
      <div className="pdf-preview__viewport" ref={viewportRef}>
        {!document && <p className="pdf-preview__placeholder">PDF preview appears after a successful build.</p>}
        <div className="pdf-preview__page" ref={pageRef} />
      </div>
    </section>
  );
}
