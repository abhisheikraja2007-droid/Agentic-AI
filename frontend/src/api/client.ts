import {
  ApiClientError,
  type ApiErrorDetail,
  type AuditDecisionRequest,
  type AuditDossier,
  type AuditStartRequest,
  type HealthResponse,
  type RerunPolygonRequest,
  type UploadBrsrResponse,
} from "../types/audit";

export const API_BASE_URL: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, "") || "http://localhost:8000";

export const ALLOWED_ARTIFACT_FILENAMES = new Set<string>([
  "t1_true_color.png",
  "t2_true_color.png",
  "t1_ndvi.png",
  "t2_ndvi.png",
  "delta_ndvi.png",
  "t1_solar_candidate.png",
  "t2_solar_candidate.png",
  "solar_candidate_change.png",
]);

async function parseJsonSafe(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    throw new ApiClientError(res.status, "INVALID_JSON", "Server returned malformed JSON response.");
  }
}

function extractError(status: number, body: unknown): ApiClientError {
  if (body && typeof body === "object") {
    const rec = body as Record<string, unknown>;
    const detail = rec.detail;
    if (detail && typeof detail === "object") {
      const d = detail as ApiErrorDetail;
      return new ApiClientError(
        status,
        String(d.code ?? "API_ERROR"),
        String(d.message ?? `Request failed with HTTP ${status}`),
      );
    }
    if (typeof detail === "string") {
      return new ApiClientError(status, "API_ERROR", detail);
    }
  }
  return new ApiClientError(status, "API_ERROR", `Request failed with HTTP ${status}`);
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, init);
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError(0, "NETWORK_ERROR", "Unable to reach backend API server.");
  }

  const parsed = await parseJsonSafe(res);
  if (!res.ok) {
    throw extractError(res.status, parsed);
  }
  if (parsed === null || typeof parsed !== "object") {
    throw new ApiClientError(res.status, "INVALID_RESPONSE", "Expected JSON object response.");
  }
  return parsed as T;
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { method: "GET", signal });
}

export function uploadBrsr(
  params: {
    companyName: string;
    file?: File;
    relativePath?: string;
    useGemini?: boolean;
  },
  signal?: AbortSignal,
): Promise<UploadBrsrResponse> {
  const form = new FormData();
  form.append("company_name", params.companyName);
  form.append("use_gemini", String(params.useGemini ?? true));
  if (params.file) {
    form.append("file", params.file);
  } else if (params.relativePath) {
    form.append("relative_path", params.relativePath);
  }
  return requestJson<UploadBrsrResponse>("/audit/upload-brsr", {
    method: "POST",
    body: form,
    signal,
  });
}

export function startAudit(payload: AuditStartRequest, signal?: AbortSignal): Promise<AuditDossier> {
  return requestJson<AuditDossier>("/audit/start", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}

export function getAudit(auditId: string, signal?: AbortSignal): Promise<AuditDossier> {
  return requestJson<AuditDossier>(`/audit/${encodeURIComponent(auditId)}`, {
    method: "GET",
    signal,
  });
}

export function getArtifactUrl(auditId: string, filename: string): string {
  if (!ALLOWED_ARTIFACT_FILENAMES.has(filename)) {
    throw new ApiClientError(400, "INVALID_ARTIFACT", `Unsupported artifact filename: ${filename}`);
  }
  return `${API_BASE_URL}/audit/${encodeURIComponent(auditId)}/artifacts/${encodeURIComponent(filename)}`;
}

export async function fetchArtifactBlob(
  auditId: string,
  filename: string,
  signal?: AbortSignal,
): Promise<string> {
  const url = getArtifactUrl(auditId, filename);
  let res: Response;
  try {
    res = await fetch(url, { method: "GET", signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiClientError(0, "NETWORK_ERROR", `Failed to fetch artifact ${filename}.`);
  }
  if (!res.ok) {
    throw new ApiClientError(res.status, "ARTIFACT_NOT_FOUND", `Artifact ${filename} unavailable (HTTP ${res.status}).`);
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export function rerunPolygon(
  auditId: string,
  payload: RerunPolygonRequest,
  signal?: AbortSignal,
): Promise<AuditDossier> {
  return requestJson<AuditDossier>(`/audit/${encodeURIComponent(auditId)}/rerun-polygon`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}

export function submitDecision(
  auditId: string,
  payload: AuditDecisionRequest,
  signal?: AbortSignal,
): Promise<AuditDossier> {
  return requestJson<AuditDossier>(`/audit/${encodeURIComponent(auditId)}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}
