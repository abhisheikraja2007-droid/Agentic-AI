import React, { useState } from "react";
import { Check, Pencil, RotateCcw, Trash2 } from "lucide-react";
import type { GeoJsonPolygon } from "../types/audit";
import { validateEpsg4326PolygonVertices } from "../utils/geometry";

interface GeometryEditorProps {
  active: boolean;
  vertices: [number, number][];
  closed: boolean;
  submitting: boolean;
  needsExactBoundary: boolean;
  onToggle: (next: boolean) => void;
  onUndo: () => void;
  onClear: () => void;
  onClosePolygon: () => void;
  onSubmit: (polygon: GeoJsonPolygon, notes: string) => Promise<boolean>;
}

export const GeometryEditor: React.FC<GeometryEditorProps> = ({
  active,
  vertices,
  closed,
  submitting,
  needsExactBoundary,
  onToggle,
  onUndo,
  onClear,
  onClosePolygon,
  onSubmit,
}) => {
  const [notes, setNotes] = useState("Analyst supplied exact site boundary.");
  const validation = closed ? validateEpsg4326PolygonVertices(vertices) : null;

  const handleConfirm = async () => {
    const check = validateEpsg4326PolygonVertices(vertices);
    if (!check.valid || !check.polygon) return;
    await onSubmit(check.polygon, notes);
  };

  return (
    <div className="geom-editor-bar">
      <div className="geom-editor-top">
        <button
          type="button"
          className={active ? "btn-amber" : "btn-secondary"}
          onClick={() => onToggle(!active)}
        >
          <Pencil size={13} aria-hidden="true" />
          {active ? "Drawing Active (Click Map)" : needsExactBoundary ? "Redraw Boundary (Required)" : "Redraw Boundary"}
        </button>

        {active && (
          <div className="geom-editor-actions">
            <span className="mono muted">{vertices.length} vertices</span>
            <button type="button" className="btn-secondary" disabled={vertices.length === 0} onClick={onUndo}>
              <RotateCcw size={12} aria-hidden="true" /> Undo
            </button>
            <button type="button" className="btn-secondary" disabled={vertices.length === 0} onClick={onClear}>
              <Trash2 size={12} aria-hidden="true" /> Clear
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={vertices.length < 3 || closed}
              onClick={onClosePolygon}
            >
              Close Polygon
            </button>
          </div>
        )}
      </div>

      {active && closed && validation && (
        <div className="geom-preview">
          {validation.valid && validation.polygon ? (
            <>
              <div className="geom-preview-meta">
                <span className="text-green">Valid EPSG:4326 Polygon</span>
                <span className="mono">
                  {vertices.length} vertices · ~{validation.areaHectares?.toFixed(2)} ha (geodesic)
                </span>
              </div>
              <div className="geom-submit-row">
                <input
                  type="text"
                  className="text-input flex-1"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Boundary revision notes"
                  aria-label="Boundary revision notes"
                />
                <button
                  type="button"
                  className="btn-primary"
                  disabled={submitting}
                  onClick={() => void handleConfirm()}
                >
                  <Check size={13} aria-hidden="true" />
                  {submitting ? "Rerunning…" : "Submit Polygon Rerun"}
                </button>
              </div>
            </>
          ) : (
            <div className="inline-error">{validation.error}</div>
          )}
        </div>
      )}
    </div>
  );
};
