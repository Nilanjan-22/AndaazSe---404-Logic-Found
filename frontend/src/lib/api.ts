import type {
  AndaazCue,
  AskResponse,
  JobStage,
  JobStatusResponse,
  RecipeArtifact,
  RecipeSummary,
} from "@/types/recipe";
import { halwa, mockStatus } from "./mockData";

const base = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");
export const mockMode = process.env.NEXT_PUBLIC_MOCK_MODE === "true";
const encode = encodeURIComponent;
type Job = { job_id: string; stage: JobStage };
type Health = { status: string; aws_region: string; bedrock_model: string };

function response<T>(status: number, data: unknown): T {
  if (status < 200 || status >= 300 || !data) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : `Recipe service request failed (${status}). Please try again.`,
    );
  }
  return data as T;
}

async function request<T>(
  path: string,
  body?: object,
  method = body ? "POST" : "GET",
): Promise<T> {
  const res = await fetch(base + "/api" + path, {
    method,
    cache: "no-store",
    signal: AbortSignal.timeout(30000),
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  }).catch(() => {
    throw new Error(
      "Couldn’t reach the recipe service. Check your connection and try again.",
    );
  });
  return response(res.status, await res.json().catch(() => null));
}

const jobs = new Map<string, { started: number; title: string }>();
const overrides = new Map<string, AndaazCue>();

export async function checkHealth(): Promise<Health> {
  return mockMode
    ? {
        status: "ok",
        aws_region: "us-east-1",
        bedrock_model: "us.amazon.nova-pro-v1:0",
      }
    : request("/health");
}

export async function uploadVideo(
  file: File,
  dish_hint = "",
  cook_name = "",
  progress?: (percent: number) => void,
): Promise<Job> {
  if (mockMode) {
    for (let i = 1; i <= 10; i++) {
      await new Promise((resolve) => setTimeout(resolve, 90));
      progress?.(i * 10);
    }
    const job_id = "mock-" + crypto.randomUUID();
    jobs.set(job_id, {
      started: Date.now(),
      title: [cook_name, dish_hint || file.name].filter(Boolean).join(" · "),
    });
    return { job_id, stage: "QUEUED" };
  }
  const form = new FormData();
  form.append("file", file);
  if (dish_hint) form.append("dish_hint", dish_hint);
  if (cook_name) form.append("cook_name", cook_name);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", base + "/api/jobs/upload");
    xhr.responseType = "json";
    xhr.timeout = 600000;
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable)
        progress?.(Math.round((100 * e.loaded) / e.total));
    };
    xhr.onerror =
      xhr.ontimeout =
      xhr.onabort =
        () => reject(new Error("Upload interrupted. Please try again."));
    xhr.onload = () => {
      try {
        resolve(response<Job>(xhr.status, xhr.response));
      } catch (error) {
        reject(error);
      }
    };
    xhr.send(form);
  });
}

export async function startDemo(live_rerun = false): Promise<Job> {
  if (!mockMode)
    return request("/jobs/demo", {
      sample_id: "gajar-halwa",
      ...(live_rerun && { live_rerun }),
    });
  jobs.set(halwa.job_id, {
    started: Date.now() - (live_rerun ? 0 : 7200),
    title: halwa.subtitle,
  });
  return { job_id: halwa.job_id, stage: live_rerun ? "QUEUED" : "COMPLETED" };
}

export async function getJobStatus(id: string): Promise<JobStatusResponse> {
  if (!mockMode) return request(`/jobs/${encode(id)}/status`);
  const job = jobs.get(id) ?? { started: Date.now(), title: halwa.subtitle };
  jobs.set(id, job);
  return mockStatus(id, job.started, job.title);
}

export async function listRecipes(): Promise<RecipeSummary[]> {
  if (!mockMode) return request("/recipes");
  const { job_id, dish_name, subtitle, total_time_min, created_at_iso } = halwa;
  return [{ job_id, dish_name, subtitle, total_time_min, created_at_iso }];
}

export async function getRecipe(id: string): Promise<RecipeArtifact> {
  if (!mockMode) return request(`/recipes/${encode(id)}`);
  return {
    ...halwa,
    job_id: id,
    cues: halwa.cues.map((c) => overrides.get(id + "/" + c.cue_id) ?? c),
  };
}

export async function overrideCue(
  id: string,
  cueId: string,
  override_value: string,
  confirmed = true,
): Promise<AndaazCue> {
  if (!mockMode)
    return request(
      `/recipes/${encode(id)}/cues/${encode(cueId)}`,
      { override_value, confirmed },
      "PATCH",
    );
  const cue = halwa.cues.find((c) => c.cue_id === cueId);
  if (!cue) throw new Error("Cue not found.");
  const updated = {
    ...cue,
    user_override_value: override_value,
    user_confirmed: confirmed,
  };
  overrides.set(id + "/" + cueId, updated);
  return updated;
}

export async function askCookAlong(
  id: string,
  question: string,
  current_step: number,
): Promise<AskResponse> {
  if (!mockMode)
    return request(`/recipes/${encode(id)}/ask`, { question, current_step });
  const recipe = await getRecipe(id);
  const cue = recipe.cues.find((c) =>
    question.toLowerCase().includes(c.ingredient_or_target.toLowerCase()),
  );
  const step = recipe.steps[current_step - 1] ?? recipe.steps[0];
  return cue
    ? {
        answer: cue.user_override_value || cue.calibrated_value,
        referenced_timestamp_sec: cue.timestamp_sec,
      }
    : { answer: step.instruction, referenced_timestamp_sec: step.start_sec };
}
