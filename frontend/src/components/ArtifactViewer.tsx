import React, { useEffect, useState } from "react";
import { Image as ImageIcon } from "lucide-react";
import { ALLOWED_ARTIFACT_FILENAMES, fetchArtifactBlob } from "../api/client";
import type { ArtifactMetadata } from "../types/audit";
import { LoadingState } from "./LoadingState";

interface ArtifactViewerProps {
  auditId: string;
  artifacts: ArtifactMetadata[];
}

export const ArtifactViewer: React.FC<ArtifactViewerProps> = ({ auditId, artifacts }) => {
  const allowedArtifacts = artifacts.filter((a) => ALLOWED_ARTIFACT_FILENAMES.has(a.filename));
  const [selectedLeft, setSelectedLeft] = useState<string>("");
  const [selectedRight, setSelectedRight] = useState<string>("");
  const [leftUrl, setLeftUrl] = useState<string | null>(null);
  const [rightUrl, setRightUrl] = useState<string | null>(null);
  const [opacity, setOpacity] = useState<number>(50);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (allowedArtifacts.length === 0) {
      setSelectedLeft("");
      setSelectedRight("");
      return;
    }
    const names = allowedArtifacts.map((a) => a.filename);
    setSelectedLeft(names.includes("t1_true_color.png") ? "t1_true_color.png" : names[0]);
    setSelectedRight(
      names.includes("t2_true_color.png")
        ? "t2_true_color.png"
        : names.includes("delta_ndvi.png")
          ? "delta_ndvi.png"
          : names[names.length - 1],
    );
  }, [auditId, artifacts.length]);

  useEffect(() => {
    if (!selectedLeft) {
      setLeftUrl(null);
      return;
    }
    const controller = new AbortController();
    let created: string | null = null;
    setLoading(true);
    setError(null);
    fetchArtifactBlob(auditId, selectedLeft, controller.signal)
      .then((url) => {
        created = url;
        setLeftUrl(url);
      })
      .catch((err) => {
        if (!(err instanceof DOMException && err.name === "AbortError")) {
          setError(err instanceof Error ? err.message : "Failed to load artifact.");
        }
      })
      .finally(() => setLoading(false));

    return () => {
      controller.abort();
      if (created) URL.revokeObjectURL(created);
    };
  }, [auditId, selectedLeft]);

  useEffect(() => {
    if (!selectedRight) {
      setRightUrl(null);
      return;
    }
    const controller = new AbortController();
    let created: string | null = null;
    fetchArtifactBlob(auditId, selectedRight, controller.signal)
      .then((url) => {
        created = url;
        setRightUrl(url);
      })
      .catch((err) => {
        if (!(err instanceof DOMException && err.name === "AbortError")) {
          setError(err instanceof Error ? err.message : "Failed to load comparison artifact.");
        }
      });

    return () => {
      controller.abort();
      if (created) URL.revokeObjectURL(created);
    };
  }, [auditId, selectedRight]);

  if (allowedArtifacts.length === 0) {
    return (
      <section className="artifact-panel" aria-label="Diagnostic Raster Viewer">
        <div className="artifact-header">
          <ImageIcon size={14} className="accent-amber" aria-hidden="true" />
          <h3>Diagnostic Raster Artifacts</h3>
        </div>
        <p className="muted">No raster artifacts generated for this audit.</p>
      </section>
    );
  }

  return (
    <section className="artifact-panel" aria-label="Diagnostic Raster Viewer">
      <div className="artifact-header">
        <div className="pane-title-row">
          <ImageIcon size={14} className="accent-amber" aria-hidden="true" />
          <h3>Diagnostic Raster Comparison</h3>
        </div>
        <div className="artifact-controls">
          <label className="control-label" htmlFor="artifact-left-select">Base</label>
          <select
            id="artifact-left-select"
            className="select-input"
            value={selectedLeft}
            onChange={(e) => setSelectedLeft(e.target.value)}
          >
            {allowedArtifacts.map((a) => (
              <option key={a.filename} value={a.filename}>{a.filename}</option>
            ))}
          </select>

          <label className="control-label" htmlFor="artifact-right-select">Overlay</label>
          <select
            id="artifact-right-select"
            className="select-input"
            value={selectedRight}
            onChange={(e) => setSelectedRight(e.target.value)}
          >
            {allowedArtifacts.map((a) => (
              <option key={a.filename} value={a.filename}>{a.filename}</option>
            ))}
          </select>

          <label className="control-label" htmlFor="artifact-opacity">Blend {opacity}%</label>
          <input
            id="artifact-opacity"
            type="range"
            min={0}
            max={100}
            value={opacity}
            onChange={(e) => setOpacity(Number(e.target.value))}
          />
        </div>
      </div>

      {loading && <LoadingState message="Loading diagnostic PNGs…" />}
      {error && <div className="inline-error">{error}</div>}

      <div className="artifact-grid">
        {leftUrl && (
          <figure className="artifact-figure">
            <img src={leftUrl} alt={`Diagnostic ${selectedLeft}`} className="artifact-img" />
            <figcaption className="mono muted">{selectedLeft}</figcaption>
          </figure>
        )}
        {rightUrl && (
          <figure className="artifact-figure">
            <div className="artifact-overlay-box">
              {leftUrl && <img src={leftUrl} alt="" className="artifact-img" />}
              <img
                src={rightUrl}
                alt={`Diagnostic ${selectedRight}`}
                className="artifact-img artifact-img-overlay"
                style={{ opacity: opacity / 100 }}
              />
            </div>
            <figcaption className="mono muted">{selectedRight} ({opacity}% overlay)</figcaption>
          </figure>
        )}
      </div>
    </section>
  );
};
