"use client";

import { useRef, useState } from "react";
import { BadgeCheck, ChevronDown, Pencil, Play, X, ZoomIn } from "lucide-react";
import { updateCueOverride, readLocal, saveLocal } from "@/lib/api";
import { clock, confidence, cueValue, type Seek } from "@/lib/recipeDisplay";
import type { AndaazCue, KeyframeEvidence, RecipeArtifact } from "@/types/recipe";
import Frame from "./Frame";

interface Props {
  id: string;
  cues: AndaazCue[];
  active?: AndaazCue;
  seek: Seek;
  update: (recipe: RecipeArtifact) => void;
}
const categories = {
  quantity: "Quantity",
  visual_doneness: "Visual doneness",
  technique_gesture: "Technique",
};

function CueCard({
  id,
  cue,
  seek,
  update,
  first,
  selected,
}: Pick<Props, "id" | "seek" | "update"> & {
  cue: AndaazCue;
  first: boolean;
  selected: boolean;
}) {
  const [open, setOpen] = useState(first);
  const [editing, setEditing] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const key = "notes/" + id + "/" + cue.cue_id;
  const [note, setNote] = useState(() => readLocal(key));
  const dialog = useRef<HTMLDialogElement>(null);
  const [zoom, setZoom] = useState<KeyframeEvidence>();
  const value = cueValue(cue);
  const target = cue.target_ingredient || cue.ingredient_or_target;
  const verified = cue.user_verified ?? cue.user_confirmed;
  async function save(form: FormData) {
    const next = String(form.get("amount")).trim();
    if (!next) {
      setError("Enter a value before saving.");
      return;
    }
    setPending(true);
    setError("");
    try {
      const result = await updateCueOverride(id, cue.cue_id, next);
      const text = String(form.get("note")).trim();
      saveLocal(key, text);
      setNote(text);
      update(result);
      setEditing(false);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Couldn’t save this change.",
      );
    } finally {
      setPending(false);
    }
  }
  return (
    <article className={"panel cue-card " + (selected ? "selected" : "")}>
      <div className="cue-heading">
        <span className="flex flex-wrap items-center gap-2">
          <button className="stamp" onClick={() => seek(cue.timestamp_sec)}>
            {clock(cue.timestamp_sec)}
          </button>
          <span className="tag">{categories[cue.category]}</span>
          <span
            className={
              "tag badge " + (verified ? "high" : cue.confidence)
            }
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
            {cue.category === "quantity" && target ? target + " — " : ""}{value}
          </strong>
          {cue.spoken_phrase_english && (
            <span className="phrase">“{cue.spoken_phrase_english}”</span>
          )}
        </button>
      </div>
      {open && (
        <div className="cue-body">
          <p>
            {cue.visual_observation}{" "}
            {!verified && cue.uncertainty_reason}
          </p>
          {note && <p className="mt-2 italic">Your note · {note}</p>}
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
            {!editing && (
              <button
                className="inline-action"
                onClick={() => {
                  setEditing(true);
                  setError("");
                }}
              >
                <Pencil size={14} />
                Adjust value
              </button>
            )}
          </div>
          {editing && (
            <form
              className="edit"
              onSubmit={(e) => {
                e.preventDefault();
                save(new FormData(e.currentTarget));
              }}
            >
              <label>
                Adjusting: {target || "Cooking state"}
                <input
                  required
                  name="amount"
                  defaultValue={value}
                  maxLength={150}
                />
              </label>
              <label>
                Optional note · this device only
                <input name="note" defaultValue={note} maxLength={400} />
              </label>
              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}
              <div className="flex gap-4">
                <button disabled={pending} className="primary">
                  {pending ? "Saving…" : "Save"}
                </button>
                <button
                  disabled={pending}
                  type="button"
                  onClick={() => setEditing(false)}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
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
          <Frame full src={zoom.presigned_url} alt={target + " " + zoom.offset_label} />
        )}
      </dialog>
    </article>
  );
}

export default function AndaazDecoderPanel({
  id,
  cues,
  active,
  seek,
  update,
}: Props) {
  return (
    <section id="decoder">
      <h2>Andaaz Decoder</h2>
      {cues.length === 0 && <p>No cues were detected in this video.</p>}
      {cues.map((cue, i) => (
        <CueCard
          key={cue.cue_id}
          cue={cue}
          id={id}
          first={i === 0}
          selected={active === cue}
          seek={seek}
          update={update}
        />
      ))}
    </section>
  );
}
