import { invoke } from "@tauri-apps/api/core";
import { getDocument, GlobalWorkerOptions } from "pdfjs-dist/legacy/build/pdf.mjs";
import type { PDFDocumentProxy, PDFDocumentLoadingTask, RenderTask } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import { useEffect, useRef, useState } from "react";
import "./pdf-preview.css";

GlobalWorkerOptions.workerSrc = workerUrl;

interface PdfPreviewProps {
  revision: number | null;
  stale: boolean;
}

export default function PdfPreview({ revision, stale }: PdfPreviewProps) {
  const [document, setDocument] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState<number | null>(null);
  const [width, setWidth] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [renderError, setRenderError] = useState("");
  const viewportRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLDivElement>(null);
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
      setDocument(null);
      setPage(1);
      return;
    }

    let disposed = false;
    let loading: PDFDocumentLoadingTask | undefined;
    let loaded = false;
    async function load() {
      try {
        const bytes = await invoke<ArrayBuffer>("read_pdf", { revision });
        if (disposed) return;
        loading = getDocument({ data: new Uint8Array(bytes) });
        const next = await loading.promise;
        if (disposed) return;
        loaded = true;
        const previous = activeLoad.current;
        activeLoad.current = loading;
        setDocument(next);
        setPage((current) => Math.min(current, next.numPages));
        void previous?.destroy().catch(() => undefined);
      } catch (error) {
        if (!disposed) setLoadError(String(error));
      }
    }
    void load();
    return () => {
      disposed = true;
      if (!loaded) void loading?.destroy().catch(() => undefined);
    };
  }, [revision]);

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
        if (!disposed) pageRef.current?.replaceChildren(canvas);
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

  const error = loadError || renderError;
  return (
    <section className="pdf-preview" aria-label="PDF preview">
      <div className="pdf-preview__controls">
        <button type="button" disabled={!document || page === 1}
          aria-label="Previous PDF page" onClick={() => setPage(page - 1)}>Previous</button>
        <output aria-live="polite">{document ? `${page} / ${document.numPages}` : "—"}</output>
        <button type="button" disabled={!document || page >= document.numPages}
          aria-label="Next PDF page" onClick={() => setPage(page + 1)}>Next</button>
        <select aria-label="PDF zoom" value={zoom ?? "fit"}
          onChange={(event) => setZoom(event.target.value === "fit" ? null : Number(event.target.value))}>
          <option value="fit">Fit width</option>
          <option value={0.75}>75%</option>
          <option value={1}>100%</option>
          <option value={1.25}>125%</option>
          <option value={1.5}>150%</option>
          <option value={2}>200%</option>
        </select>
        {stale && document && <span role="status">Preview out of date</span>}
      </div>
      {error && <p className="pdf-preview__error" role="alert">{error}</p>}
      <div className="pdf-preview__viewport" ref={viewportRef}>
        {!document && <p className="pdf-preview__placeholder">PDF preview appears after a successful build.</p>}
        <div className="pdf-preview__page" ref={pageRef} />
      </div>
    </section>
  );
}
