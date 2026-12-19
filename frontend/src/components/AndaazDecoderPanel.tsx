"use client";

import { useRef, useState } from "react";
import { BadgeCheck, ChevronDown, Play, X, ZoomIn } from "lucide-react";
import { clock, confidence, cueValue, type Seek } from "@/lib/recipeDisplay";
import type { AndaazCue, KeyframeEvidence } from "@/types/recipe";
import Frame from "./Frame";

interface Props {
  cues: AndaazCue[];
  active?: AndaazCue;
  seek: Seek;
}
const categories = {
  quantity: "Quantity",
  visual_doneness: "Visual doneness",
  technique_gesture: "Technique",
};

function CueCard({
  cue,
  seek,
  first,
  selected,
}: Pick<Props, "seek"> & {
  cue: AndaazCue;
  first: boolean;
  selected: boolean;
}) {
  const [open, setOpen] = useState(first);
  const dialog = useRef<HTMLDialogElement>(null);
  const [zoom, setZoom] = useState<KeyframeEvidence>();
  const value = cueValue(cue);
  const target = cue.target_ingredient || cue.ingredient_or_target;
  const verified = cue.user_verified ?? cue.user_confirmed;

  return (
    <article className={"panel cue-card " + (selected ? "selected" : "")}>
      <div className="cue-heading">
        <span className="flex flex-wrap items-center gap-2">
          <button className="stamp" onClick={() => seek(cue.timestamp_sec)}>
            {clock(cue.timestamp_sec)}
          </button>
          <span className="tag">{categories[cue.category]}</span>
          <span
            className={"tag badge " + (verified ? "high" : cue.confidence)}
          >
            {verified ? (
              <>
                <BadgeCheck size={14} />
                Verified by you
              </>
            ) : (
              confidence[cue.confidence]
            )}
          </span>
        </span>
        <button
          className="p-2"
          aria-label={"Toggle evidence for " + cue.ingredient_or_target}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <ChevronDown className={open ? "rotate-180" : ""} size={19} />
        </button>
        <button
          className="col-span-full grid gap-2 text-left"
          onClick={() => {
            setOpen(true);
            seek(cue.timestamp_sec);
          }}
        >
          <strong className="text-lg">
            {cue.category === "quantity" && target ? target + " — " : ""}
            {value}
          </strong>
          {cue.spoken_phrase_english && (
            <span className="phrase">“{cue.spoken_phrase_english}”</span>
          )}
        </button>
      </div>
      {open && (
        <div className="cue-body">
          <p>
            {cue.visual_observation} {!verified && cue.uncertainty_reason}
          </p>
          <div className="burst">
            {cue.frames.map((f) => (
              <button
                key={f.s3_key}
                disabled={!f.presigned_url}
                onClick={() => {
                  setZoom(f);
                  dialog.current?.showModal();
                }}
              >
                <Frame
                  src={f.presigned_url}
                  alt={cue.ingredient_or_target + " " + f.offset_label}
                />
                <span>
                  {f.offset_label.replace(/^.*\(([^)]+)\)$/, "$1")}{" "}
                  <ZoomIn size={13} />
                </span>
              </button>
            ))}
          </div>
          <div className="flex flex-wrap justify-between gap-3">
            <button
              className="inline-action"
              onClick={() => seek(cue.timestamp_sec)}
            >
              <Play size={14} />
              Jump to moment
            </button>
          </div>
        </div>
      )}
      <dialog className="lightbox" aria-label="Evidence frame" ref={dialog}>
        <div className="flex items-center justify-between gap-3 pb-4">
          <strong>
            {zoom?.offset_label} · {clock(zoom?.timestamp_sec ?? 0, true)}
          </strong>
          <button
            aria-label="Close image"
            onClick={() => dialog.current?.close()}
          >
            <X />
          </button>
        </div>
        {zoom && (
          <Frame
            full
            src={zoom.presigned_url}
            alt={target + " " + zoom.offset_label}
          />
        )}
      </dialog>
    </article>
  );
}

export default function AndaazDecoderPanel({ cues, active, seek }: Props) {
  return (
    <section id="decoder">
      <h2>Andaaz Decoder</h2>
      {cues.length === 0 && <p>No cues were detected in this video.</p>}
      {cues.map((cue, i) => (
        <CueCard
          key={cue.cue_id}
          cue={cue}
          first={i === 0}
          selected={active === cue}
          seek={seek}
        />
      ))}
    </section>
  );
}