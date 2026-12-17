import type { AndaazCue } from "@/types/recipe";

export const confidence = {
  high: "High confidence",
  medium: "Medium confidence",
  low: "Needs confirmation",
};
export function clock(seconds: number, precise = false) {
  const s = Math.floor(seconds);
  return (
    Math.floor(s / 60) +
    ":" +
    String(s % 60).padStart(2, "0") +
    (precise && seconds !== s ? String(seconds - s).slice(1, 4) : "")
  );
}
export function cueValue(c: AndaazCue) {
  return c.user_override_value || c.calibrated_value;
}
export function activeCue(cues: AndaazCue[], time: number) {
  return cues.findLast((c) => c.timestamp_sec <= time + 0.01);
}
export type Seek = (seconds: number) => void;
