import { Check, LoaderCircle, CircleAlert } from "lucide-react";
import type { JobStage, JobStatusResponse } from "@/types/recipe";

export function formatStage(stage: JobStage) {
  return stage[0] + stage.slice(1).replaceAll("_", " ").toLowerCase();
}

const stages = [
  ["UPLOADING", "Upload video", "Amazon S3"],
  ["TRANSCRIBING", "Transcribe Hinglish", "Amazon Transcribe hi-IN/en-IN"],
  ["DETECTING_CUES", "Find cooking cues", "AWS Strands"],
  ["EXTRACTING_FRAMES", "Extract keyframes", "FFmpeg 960px Burst"],
  [
    "CALIBRATING_VISION",
    "Read gestures and textures",
    "Amazon Bedrock Nova Pro",
  ],
  ["SYNTHESIZING_RECIPE", "Write the recipe", "AWS Strands"],
  ["COMPLETED", "Save recipe", "Amazon DynamoDB"],
] as const satisfies readonly [JobStage, string, string][];

export default function PipelineStepper({
  status,
}: {
  status: JobStatusResponse;
}) {
  const failed = status.stage === "FAILED";
  const current = failed
    ? Math.max(
        0,
        ...status.logs.map((log) =>
          stages.findIndex(([key]) => key === log.stage),
        ),
      )
    : stages.findIndex(([key]) => key === status.stage);
  return (
    <ol className="panel divide-y divide-border">
      {stages.map(([key, label, service], i) => {
        const done = current > i || status.stage === "COMPLETED";
        const active = current === i && !done;
        const logs = status.logs.filter(
          (log) => log.stage === key || (active && log.stage === "FAILED"),
        );
        const duration = logs.findLast(
          (log) => log.duration_ms != null,
        )?.duration_ms;
        return (
          <li
            key={key}
            className="flex items-center gap-4 py-4"
            aria-current={active ? "step" : undefined}
          >
            <span className={"dot " + (done ? "high" : active ? "low" : "")}>
              {done ? (
                <Check size={18} />
              ) : active ? (
                failed ? (
                  <CircleAlert size={18} />
                ) : (
                  <LoaderCircle className="animate-spin" size={18} />
                )
              ) : (
                i + 1
              )}
            </span>
            <div className="flex flex-1 flex-wrap items-center gap-2">
              <strong>{label}</strong>
              <span className="tag">{service}</span>
            </div>
            {duration != null && (
              <span className="text-xs tabular-nums">{duration} ms</span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
