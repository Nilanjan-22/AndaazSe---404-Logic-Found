"use client";

import { Suspense, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import PipelineStepper from "@/components/PipelineStepper";
import { getJobStatus, mockMode } from "@/lib/api";
import type { JobStatusResponse } from "@/types/recipe";

function Job() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [attempt, retry] = useState(0);
  const [data, setData] = useState<JobStatusResponse>();
  const [error, setError] = useState("");
  const status = data?.job_id === id ? data : undefined;

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await getJobStatus(id);
        if (!active) return;
        setData(next);
        setError("");
        if (next.stage === "FAILED") {
          setError(
            next.error_message ||
              "Decoding failed. Try uploading the video again.",
          );
        } else if (next.recipe_ready) {
          timer = setTimeout(
            () => router.replace("/recipes/" + encodeURIComponent(id)),
            700,
          );
        } else {
          timer = setTimeout(poll, mockMode ? 1200 : 2000);
        }
      } catch (err) {
        if (active)
          setError(
            err instanceof Error ? err.message : "Couldn’t check job status.",
          );
      }
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [id, router, attempt]);

  return (
    <main className="sheet">
      <Link href="/" className="text-link">
        ← Back to kitchen
      </Link>
      <h1>{status?.title || "Decoding your recipe"}</h1>
      {error && (
        <div className="error" role="alert">
          {error}{" "}
          {status?.stage === "FAILED" ? (
            <Link className="text-link" href="/">
              Start again
            </Link>
          ) : (
            <button
              className="text-link"
              onClick={() => {
                setError("");
                retry(attempt + 1);
              }}
            >
              Retry
            </button>
          )}
        </div>
      )}
      {status && (
        <>
          <div className="flex justify-between gap-2" role="status">
            <strong>{status.stage.replaceAll("_", " ").toLowerCase()}</strong>
            <span>{status.progress_percent}%</span>
          </div>
          <progress
            aria-label="Recipe progress"
            max={100}
            value={status.progress_percent}
          />
          <PipelineStepper status={status} />
          <details className="panel">
            <summary>Stage logs ({status.logs.length})</summary>
            {status.logs.map((log, i) => (
              <p key={i} className="mt-3 text-sm">
                <time dateTime={log.timestamp_iso}>
                  {new Date(log.timestamp_iso).toLocaleTimeString()}
                </time>
                {" · "}
                {log.stage} · {log.message}{" "}
                {log.duration_ms != null && `(${log.duration_ms} ms)`}
              </p>
            ))}
          </details>
        </>
      )}
    </main>
  );
}

export default function JobPage() {
  return (
    <Suspense fallback={<main className="sheet">Opening pipeline…</main>}>
      <Job />
    </Suspense>
  );
}
