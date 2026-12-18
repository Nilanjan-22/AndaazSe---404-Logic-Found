"use client";

import {
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type Ref,
} from "react";
import { ChevronDown, Pause, Play, AudioLines } from "lucide-react";
import { mockMode } from "@/lib/api";
import { kitchenScenes } from "@/lib/mockData";
import { activeCue, clock, confidence, type Seek } from "@/lib/recipeDisplay";
import type { RecipeArtifact, TranscriptSegment } from "@/types/recipe";
import Frame from "./Frame";

export default function VideoPlayerSync({
  recipe,
  time,
  onTime,
  ref,
}: {
  recipe: RecipeArtifact;
  time: number;
  onTime: Seek;
  ref: Ref<Seek>;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const player = useRef<HTMLDivElement>(null);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [mode, setMode] = useState<"Translated" | "Original" | "Both">("Translated");
  const {
    cues,
    video_presigned_url: url,
    video_duration_sec: duration,
  } = recipe;
  const simulate = mockMode && (!url || failed);
  const active = activeCue(cues, time);
  const near = cues.find((c) => Math.abs(c.timestamp_sec - time) <= 2);
  const still = near?.frames.toSorted((a, b) =>
    Math.abs(a.timestamp_sec - time) - Math.abs(b.timestamp_sec - time)
  )[0];
  const lines: TranscriptSegment[] = recipe.transcript?.length
    ? recipe.transcript
    : cues.map((c) => ({
        start: c.timestamp_sec, end: c.timestamp_sec + 3,
        text: c.spoken_phrase_english, original_text: c.spoken_phrase_original,
      }));
  const scene = Math.max(
    0,
    recipe.steps.findLastIndex((step) => step.start_sec <= time),
  );
  const position = useRef(0);

  function seek(t: number) {
    position.current = Math.min(duration, Math.max(0, t));
    if (video.current) video.current.currentTime = position.current;
    onTime(position.current);
  }
  useImperativeHandle(ref, () => (t) => {
    seek(t);
    if (window.matchMedia("(max-width: 959px)").matches)
      player.current?.scrollIntoView({ block: "nearest" });
  });

  useEffect(() => {
    if (!simulate || !playing) return;
    let last = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      position.current = Math.min(
        duration,
        position.current + (now - last) / 1000,
      );
      last = now;
      onTime(position.current);
      if (position.current >= duration) setPlaying(false);
    }, 150);
    return () => clearInterval(timer);
  }, [simulate, playing, onTime, duration]);

  return (
    <div ref={player} className="player scroll-mt-24">
      <div className="panel player-card">
        {simulate ? (
          <div className="film">
            <Frame
              src={still?.presigned_url || kitchenScenes[scene] || "/halwa.png"}
              alt={
                near?.spoken_phrase_english ??
                recipe.steps[scene]?.title ??
                recipe.dish_name
              }
            />
            <span className="film-label">Simulated playback</span>
            <button
              className="play"
              aria-label={playing ? "Pause" : "Play"}
              onClick={() => {
                if (time >= duration) seek(0);
                setPlaying(!playing);
              }}
            >
              {playing ? (
                <Pause fill="currentColor" />
              ) : (
                <Play fill="currentColor" />
              )}
            </button>
            <span className="subtitle">
              {near?.spoken_phrase_english ?? recipe.steps[scene]?.title}
            </span>
          </div>
        ) : url && !failed ? (
          <video
            className="aspect-video w-full bg-black"
            src={url}
            ref={video}
            controls
            playsInline
            preload="metadata"
            onLoadedMetadata={(e) => {
              if (position.current) e.currentTarget.currentTime = position.current;
            }}
            onTimeUpdate={(e) => {
              position.current = e.currentTarget.currentTime;
              onTime(position.current);
            }}
            onError={() => setFailed(true)}
          />
        ) : (
          <p className="error">
            Video unavailable. You can still explore the recipe and its cues.
          </p>
        )}
        <div className="timeline">
          <div className="flex justify-between text-xs font-semibold tabular-nums">
            <span>{clock(time)}</span>
            <span>{clock(duration)}</span>
          </div>
          <div className="track">
            <input
              type="range"
              aria-label="Seek video"
              min={0}
              max={duration}
              step="any"
              value={time}
              onChange={(e) => seek(Number(e.target.value))}
            />
            {cues.map((c) => (
              <button
                key={c.cue_id}
                className={
                  "marker " + (c.user_confirmed ? "high" : c.confidence)
                }
                style={{
                  left: (100 * c.timestamp_sec) / (duration || 1) + "%",
                }}
                aria-current={active === c ? "true" : undefined}
                aria-label={
                  clock(c.timestamp_sec) + " " + c.spoken_phrase_english
                }
                onClick={() => seek(c.timestamp_sec)}
              >
                <span
                  style={{
                    left: c.timestamp_sec / duration < 0.25 ? 0 : undefined,
                    right: c.timestamp_sec / duration > 0.75 ? 0 : undefined,
                  }}
                >
                  {c.spoken_phrase_english}
                </span>
              </button>
            ))}
          </div>
          <div className="legend" aria-label="Confidence legend">
            <strong>Confidence legend</strong>
            {Object.entries(confidence).map(([key, label]) => (
              <span key={key}>
                <i className={key} />
                {label}
              </span>
            ))}
          </div>
        </div>
      </div>
      <div className="panel transcript">
        <button
          className="flex w-full items-center gap-2 font-semibold"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          <AudioLines size={19} />
          Transcript
          <ChevronDown
            className={"ml-auto " + (expanded ? "rotate-180" : "")}
            size={18}
          />
        </button>
        {expanded && (
          <div className="mt-3">
            <div className="transcript-mode" role="group" aria-label="Transcript language">
              {(["Translated", "Original", "Both"] as const).map((option) => (
                <button key={option} aria-pressed={mode === option} onClick={() => setMode(option)}>
                  {option}
                </button>
              ))}
            </div>
            <div className="transcript-lines">
              {lines.map((line, index) => {
                const translated = line.translated_text || line.text;
                const original = line.original_text;
                const both = mode === "Both" && original && original.trim() !== translated.trim();
                return (
                  <button
                    key={index}
                    aria-current={line.start <= time && time < line.end}
                    className="line"
                    onClick={() => seek(line.start)}
                  >
                    <span className="stamp">{clock(line.start)}</span>
                    <span>
                      {mode === "Original" && original ? original : translated || "Translation unavailable"}
                      {both && <span className="original-line">{original}</span>}
                    </span>
                  </button>
                );
              })}
              {!lines.length && recipe.transcript_summary}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
