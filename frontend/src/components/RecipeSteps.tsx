"use client";

import { Flame, Play, TriangleAlert } from "lucide-react";
import type { RecipeStep } from "@/types/recipe";
import { clock, type Seek } from "@/lib/recipeDisplay";
import Frame from "./Frame";

export default function RecipeSteps({
  steps,
  seek,
}: {
  steps: RecipeStep[];
  seek: Seek;
}) {
  return (
    <section id="steps">
      <h2>Step by step</h2>
      {steps.map((step) => {
        const point = step.checkpoint;
        return (
          <article className="panel step" key={step.step_number}>
            <div className="flex flex-wrap items-center gap-3">
              <button className="stamp" onClick={() => seek(step.start_sec)}>
                <Play size={12} />
                {clock(step.start_sec)}
              </button>
              <span className="tag flex items-center gap-1">
                <Flame size={14} />
                {step.heat_level} · {step.estimated_duration_min} min
              </span>
              <label className="ml-auto flex items-center gap-2">
                <input type="checkbox" />
                Done
              </label>
            </div>
            <h3>
              {step.step_number}. {step.title}
            </h3>
            <p>{step.instruction}</p>
            {step.dadi_tip && (
              <p className="mt-3 italic text-cardamom">{step.dadi_tip}</p>
            )}
            {point && (
              <div className="checkpoint">
                <button onClick={() => seek(point.timestamp_sec)}>
                  <Frame src={point.frame_presigned_url} alt={point.label} />
                  <span className="inline-action">
                    <Play size={13} />
                    {clock(point.timestamp_sec)} · {point.label}
                  </span>
                </button>
                <div>
                  <strong>Look for this</strong>
                  <p>{point.what_to_look_for}</p>
                  <p className="mt-1">{point.what_to_smell_or_hear}</p>
                </div>
                <p className="warning">
                  <TriangleAlert size={16} />
                  <span>
                    <b>Common mistake</b> · {point.rookie_mistake_warning}
                  </span>
                </p>
              </div>
            )}
          </article>
        );
      })}
    </section>
  );
}
