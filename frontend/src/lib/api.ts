import type {
  CreateJobInput,
  Dashboard,
  DriveFolderList,
  DriveStatus,
  Job,
  JobFrames,
  Logs,
  Project,
  Provider,
  SystemStatus,
} from "./types";

const API = "/api";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function detailMessage(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "";
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((entry) => {
        if (entry && typeof entry === "object") {
          const item = entry as { loc?: unknown[]; msg?: string };
          const location = Array.isArray(item.loc) ? item.loc.slice(1).join(".") : "";
          return [location, item.msg].filter(Boolean).join(": ");
        }
        return String(entry);
      })
      .filter(Boolean)
      .join("; ");
  }
  return "";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body && !(init.body instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {}),
        ...init?.headers,
      },
    });
  } catch (error) {
    throw new ApiError(
      error instanceof Error
        ? `Cannot reach the Renderfarm backend: ${error.message}`
        : "Cannot reach the Renderfarm backend",
    );
  }

  if (!response.ok) {
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    throw new ApiError(
      detailMessage(payload) || `Request failed with HTTP ${response.status}`,
      response.status,
    );
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  dashboard: () => request<Dashboard>("/dashboard"),
  system: () => request<SystemStatus>("/system"),
  providers: () => request<Provider[]>("/providers"),
  probeLocalGpu: () =>
    request<{ probe: Record<string, unknown>; providers: Provider[] }>("/providers/local/probe", {
      method: "POST",
    }),

  projects: () => request<Project[]>("/projects"),
  project: (id: string) => request<Project>(`/projects/${id}`),
  selectBlend: (id: string, path: string) =>
    request<Project>(`/projects/${id}/select-blend`, {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  inspectProject: (id: string) =>
    request<Project>(`/projects/${id}/inspect`, { method: "POST" }),
  deleteProject: (id: string) =>
    request<{ message: string }>(`/projects/${id}`, { method: "DELETE" }),

  jobs: (params?: { status?: string; provider?: string; project_id?: string; limit?: number }) => {
    const search = new URLSearchParams();
    if (params?.status) search.set("status", params.status);
    if (params?.provider) search.set("provider", params.provider);
    if (params?.project_id) search.set("project_id", params.project_id);
    if (params?.limit) search.set("limit", String(params.limit));
    const query = search.toString();
    return request<Job[]>(`/jobs${query ? `?${query}` : ""}`);
  },
  job: (id: string) => request<Job>(`/jobs/${id}`),
  createJob: (input: CreateJobInput) =>
    request<Job>("/jobs", { method: "POST", body: JSON.stringify(input) }),
  jobAction: (id: string, action: string) =>
    request<Job>(`/jobs/${id}/${action}`, { method: "POST" }),
  deleteJob: (id: string) => request<{ message: string }>(`/jobs/${id}`, { method: "DELETE" }),
  logs: (id: string) => request<Logs>(`/jobs/${id}/logs`),
  frames: (id: string) => request<JobFrames>(`/jobs/${id}/frames`),

  driveStatus: () => request<DriveStatus>("/drive/status"),
  driveAuthUrl: () =>
    request<{ auth_url: string; state: string }>("/drive/auth-url", { method: "POST" }),
  driveDisconnect: () =>
    request<{ message: string }>("/drive/disconnect", { method: "POST" }),
  driveFolders: (parentId = "root") =>
    request<DriveFolderList>(`/drive/folders?parent_id=${encodeURIComponent(parentId)}`),
  driveSelectRoot: (folderId: string) =>
    request<DriveStatus>("/drive/select-root", {
      method: "POST",
      body: JSON.stringify({ folder_id: folderId }),
    }),
  driveCreateRoot: (name: string, parentId = "root") =>
    request<DriveStatus>("/drive/create-root", {
      method: "POST",
      body: JSON.stringify({ name, parent_id: parentId }),
    }),
};

export function uploadProject(
  file: File,
  name: string | undefined,
  onProgress: (percent: number) => void,
): Promise<Project> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file);
    if (name?.trim()) form.append("name", name.trim());

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API}/projects/upload`);
    xhr.responseType = "json";

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    };
    xhr.onerror = () =>
      reject(new ApiError("Upload failed — check that the backend is running and try again."));
    xhr.onabort = () => reject(new ApiError("Upload cancelled"));
    xhr.onload = () => {
      const payload = xhr.response;
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress(100);
        resolve(payload as Project);
        return;
      }
      reject(new ApiError(detailMessage(payload) || `Upload failed (HTTP ${xhr.status})`, xhr.status));
    };
    xhr.send(form);
  });
}

export function previewUrl(jobId: string, frame?: number): string {
  const query = frame === undefined ? "" : `?frame=${frame}`;
  return `${API}/jobs/${jobId}/preview${query}`;
}

export function videoUrl(jobId: string): string {
  return `${API}/jobs/${jobId}/video`;
}

export function jobSocketUrl(): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws/jobs`;
}
