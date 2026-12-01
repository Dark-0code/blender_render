export type ProviderId = "colab" | "kaggle" | "local";
export type JobStatus =
  | "queued"
  | "preparing"
  | "awaiting_launch"
  | "rendering"
  | "uploading"
  | "completed"
  | "failed"
  | "paused"
  | "cancelled";

export type ProjectStatus =
  | "uploaded"
  | "extracting"
  | "needs_blend_selection"
  | "inspecting"
  | "ready"
  | "invalid";

export interface Project {
  id: string;
  name: string;
  original_filename: string;
  kind: "blend" | "zip";
  size_bytes: number;
  status: ProjectStatus;
  blend_relative_path: string | null;
  blend_candidates: string[] | null;
  inspection: Record<string, unknown> | null;
  missing_assets: MissingAsset[] | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  job_count: number;
}

export interface MissingAsset {
  type?: string;
  name?: string;
  path?: string;
  library?: string;
  [key: string]: unknown;
}

export interface JobConfig {
  engine?: "cycles" | "eevee";
  device?: "auto" | "gpu" | "cpu";
  allow_cpu_fallback?: boolean;
  blender_version?: string;
  resolution_x?: number;
  resolution_y?: number;
  resolution_percentage?: number;
  frame_mode?: "animation" | "single";
  frame_start?: number;
  frame_end?: number;
  fps?: number;
  samples?: number;
  denoise?: boolean;
  output_format?: "PNG" | "JPEG" | "OPEN_EXR";
  assemble_video?: boolean;
  upload_to_drive?: boolean;
  acknowledge_missing_assets?: boolean;
  max_frame_retries?: number;
  warnings?: string[];
  [key: string]: unknown;
}

export interface Job {
  id: string;
  project_id: string;
  project_name: string;
  name: string;
  provider: ProviderId;
  status: JobStatus;
  config: JobConfig;
  total_frames: number;
  completed_frames: number;
  failed_frames: number;
  current_frame: number | null;
  progress: number;
  gpu: Record<string, unknown> | null;
  provider_job_id: string | null;
  provider_url: string | null;
  drive_output_folder_id: string | null;
  drive_output_folder_url: string | null;
  drive_final_video_url: string | null;
  remote_status: Record<string, unknown> | null;
  error: string | null;
  message: string | null;
  manual_action: string | null;
  drive_upload_progress: Record<string, unknown> | null;
  final_video_path: string | null;
  has_local_artifacts: boolean;
  has_preview: boolean;
  attempt: number;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
  remote_updated_at: string | null;
}

export interface Provider {
  id: ProviderId;
  name: string;
  kind: "cloud" | "local";
  status: "available" | "unavailable" | "unverified" | "blocked";
  configured: boolean;
  dispatchable: boolean;
  gpu_verified: boolean;
  gpu: Record<string, unknown> | null;
  gpu_label: string;
  requires_drive: boolean;
  supports_animation: boolean;
  engines: string[];
  blender_versions: string[];
  limits: string[];
  limitations: string[];
  note: string | null;
  docs_url: string | null;
  action: string | null;
  checked_at: string | null;
}

export interface DashboardStats {
  total_jobs: number;
  completed_jobs: number;
  failed_jobs: number;
  running_jobs: number;
  queued_jobs: number;
  paused_jobs: number;
  total_frames_rendered: number;
}

export interface Dashboard {
  stats: DashboardStats;
  recent_jobs: Job[];
  recent_projects: Project[];
  active_jobs: Job[];
  drive_connected: boolean;
  drive_email: string | null;
  providers: Provider[];
}

export interface DriveStatus {
  configured: boolean;
  connected: boolean;
  account_email: string | null;
  scopes: string[];
  root_folder_id: string | null;
  root_folder_url: string | null;
  root_folder_name: string | null;
  error: string | null;
  redirect_uri: string | null;
}

export interface DriveFolder {
  id: string;
  name: string;
  parents: string[];
}

export interface DriveFolderList {
  folders: DriveFolder[];
  parent_id: string;
}

export interface SystemStatus {
  app_name: string;
  app_version: string;
  environment: string;
  blender: {
    available: boolean;
    path: string | null;
    version: string | null;
    error: string | null;
    [key: string]: unknown;
  };
  ffmpeg: {
    available: boolean;
    path: string | null;
    version: string | null;
    error: string | null;
  };
  drive: DriveStatus;
  providers: Provider[];
  limits: Record<string, number>;
  supported_cloud_versions: Array<{
    version: string;
    label: string;
    size_mb: string;
    url: string;
  }>;
  kaggle_policy: {
    blocked: boolean;
    reason: string;
    policy_url: string;
    quota_note: string;
    alternative: string;
  };
  docs: Record<string, string>;
}

export interface Logs {
  job_id: string;
  logs: string;
  path: string | null;
  truncated: boolean;
}

export interface JobFrames {
  job_id: string;
  frame_start: number;
  frame_end: number;
  output_format: string;
  previewable: boolean;
  completed: number[];
  missing: number[];
  total: number;
}

export interface RenderConfigInput {
  engine: "cycles" | "eevee";
  device: "auto" | "gpu" | "cpu";
  allow_cpu_fallback: boolean;
  blender_version: string;
  resolution_x: number;
  resolution_y: number;
  resolution_percentage: number;
  frame_mode: "animation" | "single";
  frame_start: number;
  frame_end: number;
  fps: number;
  samples: number;
  denoise: boolean;
  output_format: "PNG" | "JPEG" | "OPEN_EXR";
  assemble_video: boolean;
  upload_to_drive: boolean;
  acknowledge_missing_assets: boolean;
  max_frame_retries: number;
}

export interface CreateJobInput {
  project_id: string;
  provider: ProviderId;
  name?: string;
  config: RenderConfigInput;
}
