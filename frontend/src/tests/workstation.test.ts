import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getArtifactUrl,
  getAudit,
  getHealth,
  rerunPolygon,
  startAudit,
  submitDecision,
  uploadBrsr,
} from "../api/client";
import { ApiClientError } from "../types/audit";
import { formatMetric } from "../utils/formatting";
import { validateEpsg4326PolygonVertices } from "../utils/geometry";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Geometry validation (EPSG:4326)", () => {
  it("accepts a valid non-intersecting polygon and closes the ring", () => {
    const res = validateEpsg4326PolygonVertices([
      [71.905, 27.53],
      [71.935, 27.53],
      [71.935, 27.555],
      [71.905, 27.555],
    ]);
    expect(res.valid).toBe(true);
    expect(res.polygon?.coordinates[0][0]).toEqual(res.polygon?.coordinates[0][4]);
    expect(res.areaHectares).toBeGreaterThan(0);
  });

  it("rejects fewer than 3 distinct vertices and duplicate degenerate vertices", () => {
    expect(validateEpsg4326PolygonVertices([[71.9, 27.5], [71.91, 27.51]]).valid).toBe(false);
    expect(
      validateEpsg4326PolygonVertices([
        [71.9, 27.5],
        [71.9, 27.5],
        [71.91, 27.51],
      ]).valid,
    ).toBe(false);
  });

  it("rejects out-of-range longitude, latitude, and NaN/Infinity", () => {
    expect(validateEpsg4326PolygonVertices([[190, 27], [71, 27], [71, 28]]).valid).toBe(false);
    expect(validateEpsg4326PolygonVertices([[71, 95], [71, 27], [72, 28]]).valid).toBe(false);
    expect(validateEpsg4326PolygonVertices([[Number.NaN, 27], [71, 27], [72, 28]]).valid).toBe(false);
    expect(validateEpsg4326PolygonVertices([[Number.POSITIVE_INFINITY, 27], [71, 27], [72, 28]]).valid).toBe(false);
  });

  it("rejects self-intersecting bowtie polygons", () => {
    const res = validateEpsg4326PolygonVertices([
      [0, 0],
      [2, 2],
      [2, 0],
      [0, 2],
    ]);
    expect(res.valid).toBe(false);
    expect(res.error).toContain("self-intersect");
  });
});

describe("API client", () => {
  it("parses health response and handles network/malformed JSON errors", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "ok",
          service: "esg-geo-auditor",
          ledger: { available: true },
          checkpoint_store: { available: true },
          docker: { available: false },
          gemini: { configured: false },
        }),
        { status: 200 },
      ),
    );
    const h = await getHealth();
    expect(h.status).toBe("ok");
    expect(h.docker.available).toBe(false);

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response("NOT_JSON", { status: 200 }));
    await expect(getHealth()).rejects.toMatchObject({ code: "INVALID_JSON" });

    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(getHealth()).rejects.toMatchObject({ code: "NETWORK_ERROR" });
  });

  it("handles HTTP errors, FormData upload, start, get, rerun, decision, and artifact encoding", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ document_id: "doc_1", claims: [] }), { status: 200 }));
    const file = new File([new Uint8Array([37, 80, 68, 70, 45])], "test.pdf", { type: "application/pdf" });
    const up = await uploadBrsr({ companyName: "TestCo", file });
    expect(up.document_id).toBe("doc_1");
    expect(fetchMock.mock.calls[0][1]?.body).toBeInstanceOf(FormData);

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ audit_id: "a_1" }), { status: 200 }));
    const st = await startAudit({ document_id: "doc_1", claim_id: "c_1" });
    expect(st.audit_id).toBe("a_1");

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ audit_id: "a_1" }), { status: 200 }));
    expect((await getAudit("a_1")).audit_id).toBe("a_1");

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ audit_id: "a_1", audit_version: 2 }), { status: 200 }));
    expect((await rerunPolygon("a_1", { geometry: { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] } })).audit_version).toBe(2);

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: "HITL_NOT_PENDING", message: "Locked" } }), { status: 409 }));
    await expect(submitDecision("a_1", { decision: "APPROVED", analyst_notes: "" })).rejects.toBeInstanceOf(ApiClientError);

    expect(getArtifactUrl("audit 1", "t1_true_color.png")).toContain("audit%201");
    expect(() => getArtifactUrl("a_1", "../.env")).toThrow(ApiClientError);
  });

  it("formats null metrics as N/A and never 0", () => {
    expect(formatMetric(null, 2, "ha")).toBe("N/A");
    expect(formatMetric(undefined, 4)).toBe("N/A");
    expect(formatMetric(0, 2, "ha")).toBe("0.00 ha");
  });
});
