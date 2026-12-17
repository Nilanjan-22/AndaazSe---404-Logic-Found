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
  timeoutMs = 30_000,
): Promise<T> {
  const signal = AbortSignal.timeout(timeoutMs);
  const res = await fetch(base + "/api" + path, {
    method,
    cache: "no-store",
    signal,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  }).catch(() => {
    if (signal.aborted) {
      throw new Error("The request timed out. Please try again.");
    }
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
  return [
    {
      job_id,
      dish_name,
      subtitle,
      total_time_min,
      created_at_iso,
      cook_name: "Dadi",
      cue_count: halwa.cues.length,
    },
  ];
}

export async function getRecipe(id: string): Promise<RecipeArtifact> {
  if (!mockMode) return request(`/recipes/${encode(id)}`);
  return {
    ...halwa,
    job_id: id,
    cues: halwa.cues.map((c) => {
      const key = id + "/" + c.cue_id;
      const value = readLocal("override/" + key);
      return (
        overrides.get(key) ??
        (value ? { ...c, user_confirmed: true, user_override_value: value } : c)
      );
    }),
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
  saveLocal("override/" + id + "/" + cueId, confirmed ? override_value : "");
  return updated;
}

export async function askCookAlong(
  id: string,
  question: string,
  current_step: number,
): Promise<AskResponse> {
  if (!mockMode)
    return request(
      `/recipes/${encode(id)}/ask`,
      { question, current_step },
      "POST",
      45_000,
    );
  const recipe = await getRecipe(id);
  const step = recipe.steps[current_step - 1] ?? recipe.steps[0];
  const q = question.toLowerCase();
  const [ghee, color, sugar, spice, finish] = recipe.cues;
  const reply = (answer: string, referenced_timestamp_sec: number) => ({
    answer,
    referenced_timestamp_sec,
  });
  const value = (cue: AndaazCue) =>
    cue.user_override_value || cue.calibrated_value;
  if (/jaggery|\bgur\b/.test(q))
    return reply(
      "Dadi uses sugar here. For jaggery, wait until the milk has completely reduced. Lower the heat and fold in grated jaggery a little at a time, tasting as you go. Adding it to liquid milk can cause curdling.",
      sugar.timestamp_sec,
    );
  if (/watery|runny|wet|liquid/.test(q)) {
    if (current_step >= 3)
      return reply(
        "Sugar draws water out of the carrots. Stir uncovered over medium-low heat until the syrup disappears and the halwa gathers into a soft mound.",
        spice.timestamp_sec,
      );
    return reply(
      "Keep the pan uncovered over medium-low heat. Scrape the bottom often. Wait until a spoon leaves a clear trail for a second before adding sugar.",
      recipe.steps[1].checkpoint!.timestamp_sec,
    );
  }
  if (/separat|chhod|done|ready|finish/.test(q))
    return reply(
      "Look for " +
        value(finish).toLowerCase() +
        ". Draw the spoon through the centre. When the path stays clear and you hear a gentle sizzle, turn off the heat while the strands are still soft.",
      finish.timestamp_sec,
    );
  if (/sugar|cheeni/.test(q)) {
    const people =
      Number(q.match(/(\d+)\s*(people|servings|portions)/)?.[1]) ||
      recipe.servings_base;
    const amount = sugar.user_override_value
      ? value(sugar) + " for four"
      : (100 * people) / recipe.servings_base + " g for " + people;
    return reply(
      "Use " +
        amount +
        ". Add only after the milk reduces, then taste a cooled spoonful before sweetening further.",
      sugar.timestamp_sec,
    );
  }
  if (/ghee/.test(q))
    return reply(
      "Melt " +
        value(ghee) +
        " in the kadhai. Tilt the pan to coat the base before adding carrots.",
      ghee.timestamp_sec,
    );
  if (/elaichi|cardamom/.test(q))
    return reply(
      "Start with " +
        value(spice) +
        " of freshly ground cardamom when the syrup has cooked off. Taste before adding more.",
      spice.timestamp_sec,
    );
  if (/carrot|gajar|colour|color/.test(q))
    return reply(
      value(color) +
        " are ready for milk. The strands should soften and shrink by about a third.",
      color.timestamp_sec,
    );
  return reply(
    step.instruction + " " + (step.checkpoint?.what_to_look_for ?? ""),
    step.checkpoint?.timestamp_sec ?? step.start_sec,
  );
}

// Storage may be unavailable in private browsing. Keep session edits usable.
export function readLocal(key: string) {
  try {
    return localStorage.getItem("andaaz/" + key) ?? "";
  } catch {
    return "";
  }
}
export function saveLocal(key: string, value: string) {
  try {
    localStorage.setItem("andaaz/" + key, value);
  } catch {
    /* Session state is still available. */
  }
}
