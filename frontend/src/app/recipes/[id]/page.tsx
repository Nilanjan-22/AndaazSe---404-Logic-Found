"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { getRecipe, mockMode } from "@/lib/api";
import type { RecipeArtifact } from "@/types/recipe";

function Recipe() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<RecipeArtifact>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    getRecipe(id)
      .then((recipe) => {
        if (active) setData(recipe);
      })
      .catch((err) => {
        if (active) setError(err.message);
      });
    return () => {
      active = false;
    };
  }, [id, attempt]);

  return (
    <main className="sheet">
      <Link href="/" className="text-link">
        ← Back to kitchen
      </Link>
      {error ? (
        <p className="error" role="alert">
          {error}{" "}
          <button
            className="text-link"
            onClick={() => {
              setError("");
              retry(attempt + 1);
            }}
          >
            Retry
          </button>
        </p>
      ) : data?.job_id !== id ? (
        <p>Loading recipe…</p>
      ) : (
        <>
          {mockMode && <div className="eyebrow mt-6">Sample recipe</div>}
          <h1>{data.dish_name}</h1>
          <p>{data.transcript_summary}</p>
          <p className="my-5 font-semibold">
            {data.ingredients.length} calibrated ingredients ·{" "}
            {data.total_time_min} min · Serves {data.servings_base}
          </p>
          <section className="panel">
            <h2>Andaaz Decoder</h2>
            {data.cues.map((cue) => (
              <details key={cue.cue_id} className="border-t border-border py-4">
                <summary>
                  <span className="font-semibold">
                    “{cue.spoken_phrase_original}”
                  </span>
                  <span className="mt-2 flex flex-wrap items-center gap-3">
                    {cue.user_override_value || cue.calibrated_value}
                    <span className={"tag " + cue.confidence}>
                      {cue.confidence === "low"
                        ? "Needs confirmation"
                        : cue.confidence + " confidence"}
                    </span>
                  </span>
                </summary>
                <p className="mt-3">
                  {cue.visual_observation} {cue.uncertainty_reason}
                </p>
                <div className="mt-3 grid grid-cols-3 gap-2">
                  {cue.frames.map(
                    (frame) =>
                      frame.presigned_url && (
                        <figure key={frame.s3_key}>
                          {/* Presigned URLs expire and SVG mock frames are already inline. */}
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            className="w-full rounded-lg"
                            src={frame.presigned_url}
                            alt={
                              cue.ingredient_or_target +
                              " " +
                              frame.offset_label
                            }
                          />
                          <figcaption className="text-xs">
                            {frame.offset_label}
                          </figcaption>
                        </figure>
                      ),
                  )}
                </div>
              </details>
            ))}
          </section>
        </>
      )}
    </main>
  );
}

export default function RecipePage() {
  return (
    <Suspense fallback={<main className="sheet">Opening recipe…</main>}>
      <Recipe />
    </Suspense>
  );
}
