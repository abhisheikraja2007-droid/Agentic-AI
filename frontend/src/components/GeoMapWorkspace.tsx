import React, { useEffect, useMemo, useRef, useState } from "react";
import { Layers, Map as MapIcon } from "lucide-react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { AuditDossier, GeoJsonGeometry, GeoJsonPolygon } from "../types/audit";
import { computeGeodesicAreaHectares } from "../utils/geometry";
import { ArtifactViewer } from "./ArtifactViewer";
import { GeometryEditor } from "./GeometryEditor";
import { StatusBadge } from "./StatusBadge";

interface GeoMapWorkspaceProps {
  audit: AuditDossier | null;
  selectedRevisionVersion: number | null;
  runningAudit: boolean;
  onRerunPolygon: (geometry: GeoJsonPolygon, notes: string) => Promise<boolean>;
}

type BasemapMode = "satellite" | "dark";

function createStyle(mode: BasemapMode): maplibregl.StyleSpecification {
  if (mode === "satellite") {
    return {
      version: 8,
      sources: {
        esri: {
          type: "raster",
          tiles: [
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
          ],
          tileSize: 256,
          attribution: "Tiles &copy; Esri — Source: Esri, Maxar, Earthstar Geographics",
        },
      },
      layers: [{ id: "esri-sat", type: "raster", source: "esri" }],
    };
  }
  return {
    version: 8,
    sources: {
      carto: {
        type: "raster",
        tiles: [
          "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
        ],
        tileSize: 256,
        attribution: "&copy; OpenStreetMap contributors &copy; CARTO",
      },
    },
    layers: [{ id: "carto-dark", type: "raster", source: "carto" }],
  };
}

function getBoundsFromGeometry(geom: GeoJsonGeometry): [[number, number], [number, number]] | null {
  const ring = geom.type === "Polygon" ? geom.coordinates[0] : geom.coordinates[0]?.[0];
  if (!ring || ring.length === 0) return null;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of ring) {
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  }
  if (!Number.isFinite(minX)) return null;
  return [
    [minX, minY],
    [maxX, maxY],
  ];
}

export const GeoMapWorkspace: React.FC<GeoMapWorkspaceProps> = ({
  audit,
  selectedRevisionVersion,
  runningAudit,
  onRerunPolygon,
}) => {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [basemap, setBasemap] = useState<BasemapMode>("satellite");
  const [drawActive, setDrawActive] = useState(false);
  const [drawVertices, setDrawVertices] = useState<[number, number][]>([]);
  const [drawClosed, setDrawClosed] = useState(false);

  const needsExact = audit?.preliminary_verdict?.verdict === "NEEDS_EXACT_BOUNDARY";

  useEffect(() => {
    if (needsExact) {
      setDrawActive(true);
    }
  }, [needsExact, audit?.audit_id]);

  const activeRevision = useMemo(() => {
    if (!audit) return null;
    if (selectedRevisionVersion !== null) {
      const found = audit.geometry_revisions.find((r) => r.audit_version === selectedRevisionVersion);
      if (found) return found;
    }
    return audit.geometry_revisions[audit.geometry_revisions.length - 1] ?? null;
  }, [audit, selectedRevisionVersion]);

  const activeGeometry: GeoJsonGeometry | null =
    activeRevision?.geometry ?? audit?.geometry_provenance?.geometry ?? null;

  const activeConfidence =
    activeRevision?.geometry_confidence ?? audit?.geometry_confidence ?? "unresolved";

  const backendAreaHa = audit?.geometry_provenance?.estimated_area_hectares ?? null;
  const displayAreaHa = useMemo(() => {
    if (backendAreaHa !== null && activeRevision?.audit_version === audit?.audit_version) {
      return backendAreaHa;
    }
    if (activeGeometry?.type === "Polygon" && activeGeometry.coordinates[0]) {
      return computeGeodesicAreaHectares(activeGeometry.coordinates[0]);
    }
    return backendAreaHa;
  }, [backendAreaHa, activeGeometry, activeRevision, audit?.audit_version]);

  useEffect(() => {
    if (!mapContainerRef.current) return;
    const map = new maplibregl.Map({
      container: mapContainerRef.current,
      style: createStyle("satellite"),
      center: [78.9629, 20.5937],
      zoom: 4,
    });
    map.addControl(new maplibregl.NavigationControl(), "top-right");
    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.setStyle(createStyle(basemap));
  }, [basemap]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const syncLayers = () => {
      if (map.getLayer("audit-aoi-fill")) map.removeLayer("audit-aoi-fill");
      if (map.getLayer("audit-aoi-line")) map.removeLayer("audit-aoi-line");
      if (map.getSource("audit-aoi")) map.removeSource("audit-aoi");

      if (activeGeometry) {
        map.addSource("audit-aoi", {
          type: "geojson",
          data: {
            type: "Feature",
            properties: {},
            geometry: activeGeometry,
          },
        });
        map.addLayer({
          id: "audit-aoi-fill",
          type: "fill",
          source: "audit-aoi",
          paint: { "fill-color": "#f59e0b", "fill-opacity": 0.18 },
        });
        map.addLayer({
          id: "audit-aoi-line",
          type: "line",
          source: "audit-aoi",
          paint: { "line-color": "#f59e0b", "line-width": 2.5 },
        });
        const bounds = getBoundsFromGeometry(activeGeometry);
        if (bounds) {
          map.fitBounds(bounds, { padding: 48, maxZoom: 14, duration: 500 });
        }
      }
    };

    if (map.isStyleLoaded()) {
      syncLayers();
    } else {
      map.once("style.load", syncLayers);
    }
  }, [activeGeometry, basemap]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const handleClick = (e: maplibregl.MapMouseEvent) => {
      if (!drawActive || drawClosed) return;
      const pt: [number, number] = [Number(e.lngLat.lng.toFixed(6)), Number(e.lngLat.lat.toFixed(6))];
      setDrawVertices((prev) => [...prev, pt]);
    };

    map.on("click", handleClick);
    map.getCanvas().style.cursor = drawActive && !drawClosed ? "crosshair" : "";
    return () => {
      map.off("click", handleClick);
      map.getCanvas().style.cursor = "";
    };
  }, [drawActive, drawClosed]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const syncDrawLayers = () => {
      for (const lid of ["draw-poly-fill", "draw-line", "draw-pts"]) {
        if (map.getLayer(lid)) map.removeLayer(lid);
      }
      if (map.getSource("draw-geom")) map.removeSource("draw-geom");

      if (!drawActive || drawVertices.length === 0) return;

      interface LocalFeature {
        type: "Feature";
        properties: Record<string, unknown>;
        geometry:
          | { type: "Point"; coordinates: [number, number] }
          | { type: "LineString"; coordinates: [number, number][] }
          | { type: "Polygon"; coordinates: [number, number][][] };
      }
      const features: LocalFeature[] = drawVertices.map((pt, idx) => ({
        type: "Feature",
        properties: { idx },
        geometry: { type: "Point", coordinates: pt },
      }));

      if (drawVertices.length >= 2) {
        const lineCoords = drawClosed ? [...drawVertices, drawVertices[0]] : drawVertices;
        features.push({
          type: "Feature",
          properties: {},
          geometry: { type: "LineString", coordinates: lineCoords },
        });
      }
      if (drawClosed && drawVertices.length >= 3) {
        features.push({
          type: "Feature",
          properties: {},
          geometry: { type: "Polygon", coordinates: [[...drawVertices, drawVertices[0]]] },
        });
      }

      map.addSource("draw-geom", {
        type: "geojson",
        data: { type: "FeatureCollection", features },
      });
      map.addLayer({
        id: "draw-poly-fill",
        type: "fill",
        source: "draw-geom",
        filter: ["==", "$type", "Polygon"],
        paint: { "fill-color": "#22c55e", "fill-opacity": 0.2 },
      });
      map.addLayer({
        id: "draw-line",
        type: "line",
        source: "draw-geom",
        filter: ["==", "$type", "LineString"],
        paint: { "line-color": "#22c55e", "line-width": 2 },
      });
      map.addLayer({
        id: "draw-pts",
        type: "circle",
        source: "draw-geom",
        filter: ["==", "$type", "Point"],
        paint: { "circle-radius": 5, "circle-color": "#22c55e", "circle-stroke-width": 1.5, "circle-stroke-color": "#09090b" },
      });
    };

    if (map.isStyleLoaded()) {
      syncDrawLayers();
    } else {
      map.once("style.load", syncDrawLayers);
    }
  }, [drawActive, drawVertices, drawClosed, basemap]);

  const handleSubmitPolygon = async (poly: GeoJsonPolygon, notes: string): Promise<boolean> => {
    const ok = await onRerunPolygon(poly, notes);
    if (ok) {
      setDrawActive(false);
      setDrawVertices([]);
      setDrawClosed(false);
    }
    return ok;
  };

  return (
    <main className="pane center-pane" aria-label="Geospatial Map and Raster Workspace">
      <div className="pane-header">
        <div className="pane-title-row">
          <MapIcon size={15} className="accent-amber" aria-hidden="true" />
          <h2>Geospatial Workspace</h2>
        </div>

        <div className="map-toolbar">
          {audit && (
            <>
              <StatusBadge label={activeConfidence} tone={activeConfidence === "buffered_centroid" ? "amber" : "green"} mono />
              {displayAreaHa !== null && <StatusBadge label={`${displayAreaHa.toFixed(2)} ha`} tone="neutral" mono />}
            </>
          )}
          <div className="basemap-toggle" role="group" aria-label="Basemap layer">
            <Layers size={13} aria-hidden="true" />
            <button
              type="button"
              className={basemap === "satellite" ? "tab-btn tab-active" : "tab-btn"}
              onClick={() => setBasemap("satellite")}
            >
              Satellite
            </button>
            <button
              type="button"
              className={basemap === "dark" ? "tab-btn tab-active" : "tab-btn"}
              onClick={() => setBasemap("dark")}
            >
              Dark Map
            </button>
          </div>
        </div>
      </div>

      {audit && (
        <GeometryEditor
          active={drawActive}
          vertices={drawVertices}
          closed={drawClosed}
          submitting={runningAudit}
          needsExactBoundary={needsExact}
          onToggle={(next) => {
            setDrawActive(next);
            if (!next) {
              setDrawVertices([]);
              setDrawClosed(false);
            }
          }}
          onUndo={() => {
            setDrawClosed(false);
            setDrawVertices((prev) => prev.slice(0, -1));
          }}
          onClear={() => {
            setDrawClosed(false);
            setDrawVertices([]);
          }}
          onClosePolygon={() => {
            if (drawVertices.length >= 3) setDrawClosed(true);
          }}
          onSubmit={handleSubmitPolygon}
        />
      )}

      <div className="map-wrapper">
        <div ref={mapContainerRef} className="map-canvas" />
        {!audit && (
          <div className="map-empty-overlay">
            <p>Launch a benchmark or run an audit to inspect site geometry on MapLibre GL.</p>
          </div>
        )}
        {audit && !activeGeometry && (
          <div className="map-empty-overlay">
            <p>Geometry is unresolved ({activeConfidence}). Use Redraw Boundary to supply an EPSG:4326 polygon.</p>
          </div>
        )}
      </div>

      {audit && <ArtifactViewer auditId={audit.audit_id} artifacts={audit.artifacts} />}
    </main>
  );
};
