import type {
  AndaazCue,
  JobStatusResponse,
  RecipeArtifact,
  VisualCheckpoint,
} from "@/types/recipe";

function frame(target: string, phase: number) {
  const x = 105 + phase * 26;
  const color =
    target === "milk" ? "#efbe88" : target === "finish" ? "#b9421b" : "#de612c";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180">
    <rect width="320" height="180" fill="#eddbc3"/>
    <ellipse cx="160" cy="116" rx="124" ry="58" fill="#69412e"/>
    <ellipse cx="160" cy="106" rx="118" ry="55" fill="#f6b747"/>
    <ellipse cx="160" cy="106" rx="${115 - phase * 3}" ry="50" fill="${color}"/>
    <path d="M85 100l28 14m18 12l24-9m35-32l21 11m-2 28l24-8m-83-33l20 10" stroke="#ffac53" stroke-width="6" stroke-linecap="round"/>
    <path d="M${x} 72l96-80" stroke="#866047" stroke-width="16"/>
    <ellipse cx="${x}" cy="72" rx="31" ry="19" fill="#583727"/>
    <ellipse cx="${x}" cy="${70 + phase * 10}" rx="21" ry="10" fill="${target === "sugar" ? "#fffdf9" : target === "spice" ? "#858142" : "#ffc65a"}"/>
  </svg>`;
  return "data:image/svg+xml," + encodeURIComponent(svg);
}

function cue(data: Omit<AndaazCue, "frames" | "user_confirmed">): AndaazCue {
  return {
    ...data,
    user_confirmed: false,
    frames: ["before (-1.5s)", "exact (0.0s)", "after (+1.5s)"].map(
      (offset_label, i) => ({
        offset_label,
        timestamp_sec: data.timestamp_sec + (i - 1) * 1.5,
        s3_key: `frames/demo-gajar-halwa/${data.cue_id}-${i}.jpg`,
        presigned_url: frame(data.cue_id, i),
      }),
    ),
  };
}

function checkpoint(
  key: string,
  timestamp_sec: number,
  label: string,
  what_to_look_for: string,
  what_to_smell_or_hear: string,
  rookie_mistake_warning: string,
): VisualCheckpoint {
  return {
    label,
    timestamp_sec,
    what_to_look_for,
    what_to_smell_or_hear,
    rookie_mistake_warning,
    frame_s3_key: `frames/demo-gajar-halwa/${key}-1.jpg`,
    frame_presigned_url: frame(key, 1),
  };
}

export const halwa: RecipeArtifact = {
  job_id: "demo-gajar-halwa",
  dish_name: "Gajar Ka Halwa",
  subtitle: "Dadi’s Winter Gajar Ka Halwa",
  servings_base: 4,
  total_time_min: 50,
  difficulty_for_first_timer: "Beginner-Friendly",
  video_s3_key: "uploads/demo-gajar-halwa.mp4",
  video_duration_sec: 150,
  transcript_summary:
    "Dadi slowly cooks grated red winter carrots in whole milk. She waits for the milk to disappear before adding sugar, then finishes with cardamom and slivered nuts.",
  detected_languages: ["hi-IN", "en-IN"],
  created_at_iso: "2026-12-17T08:30:00Z",
  ingredients: [
    {
      name: "Red carrots",
      dadi_phrase: "aadha kilo laal gajar",
      calibrated_quantity: "500 g, grated",
      base_amount: 500,
      unit: "g",
      confidence: "high",
    },
    {
      name: "Desi ghee",
      dadi_phrase: "thoda sa desi ghee",
      calibrated_quantity: "1½ tbsp (22 ml)",
      base_amount: 1.5,
      unit: "tbsp",
      cue_id: "ghee",
      confidence: "high",
    },
    {
      name: "Whole milk",
      dadi_phrase: "aadha litre doodh",
      calibrated_quantity: "500 ml",
      base_amount: 500,
      unit: "ml",
      confidence: "high",
    },
    {
      name: "Sugar",
      dadi_phrase: "andaze se cheeni",
      calibrated_quantity: "½ cup (100 g)",
      base_amount: 100,
      unit: "g",
      cue_id: "sugar",
      confidence: "medium",
    },
    {
      name: "Ground green cardamom",
      dadi_phrase: "ek chutki elaichi",
      calibrated_quantity: "⅛ tsp",
      base_amount: 0.125,
      unit: "tsp",
      cue_id: "spice",
      confidence: "low",
    },
    {
      name: "Almonds and pistachios",
      dadi_phrase: "do chamach meve",
      calibrated_quantity: "2 tbsp, slivered",
      base_amount: 2,
      unit: "tbsp",
      confidence: "high",
    },
  ],
  cues: [
    cue({
      cue_id: "ghee",
      category: "vague_quantity",
      timestamp_sec: 12,
      spoken_phrase_original: "Kadhai mein thoda sa desi ghee daal do",
      spoken_phrase_english: "Add a little desi ghee to the pan.",
      vague_term: "thoda sa",
      ingredient_or_target: "Desi ghee",
      visual_observation: "One heaped steel tablespoon melts into a thin film.",
      calibrated_value: "1½ tbsp (22 ml)",
      numeric_amount: 1.5,
      numeric_unit: "tbsp",
      confidence: "high",
    }),
    cue({
      cue_id: "color",
      category: "visual_doneness",
      timestamp_sec: 38,
      spoken_phrase_original: "Bhuno jab tak rang badal jaye",
      spoken_phrase_english: "Sauté until the colour changes.",
      vague_term: "rang badal jaye",
      ingredient_or_target: "Carrots",
      visual_observation:
        "The shreds soften and lose about a third of their volume.",
      calibrated_value: "Glossy, deep orange carrots",
      confidence: "high",
    }),
    cue({
      cue_id: "sugar",
      category: "vague_quantity",
      timestamp_sec: 96,
      spoken_phrase_original: "Ab andaze se cheeni daalo",
      spoken_phrase_english: "Now add sugar by feel.",
      vague_term: "andaze se",
      ingredient_or_target: "Sugar",
      visual_observation:
        "Dadi tips a half-filled steel katori into the reduced milk.",
      calibrated_value: "½ cup (100 g)",
      numeric_amount: 100,
      numeric_unit: "g",
      confidence: "medium",
      uncertainty_reason: "The bowl’s depth is partly hidden.",
    }),
    cue({
      cue_id: "spice",
      category: "vague_quantity",
      timestamp_sec: 115,
      spoken_phrase_original: "Bas ek chutki elaichi",
      spoken_phrase_english: "Just a pinch of cardamom.",
      vague_term: "ek chutki",
      ingredient_or_target: "Cardamom",
      visual_observation:
        "Two fingertips open above the pan behind a cloud of steam.",
      calibrated_value: "⅛ tsp",
      numeric_amount: 0.125,
      numeric_unit: "tsp",
      confidence: "low",
      uncertainty_reason:
        "Steam hides the pinch. Confirm the amount before adding.",
    }),
    cue({
      cue_id: "finish",
      category: "visual_doneness",
      timestamp_sec: 141,
      spoken_phrase_original: "Jab ghee chhod de, gas band kar do",
      spoken_phrase_english: "Turn off the heat when the ghee separates.",
      vague_term: "ghee chhod de",
      ingredient_or_target: "Halwa",
      visual_observation:
        "Tiny golden beads collect along the edge as the spoon clears a path.",
      calibrated_value: "Golden droplets at the edges",
      confidence: "high",
    }),
  ],
  steps: [
    {
      step_number: 1,
      title: "Soften the carrots",
      start_sec: 0,
      end_sec: 42,
      heat_level: "Medium",
      estimated_duration_min: 10,
      instruction:
        "Peel and grate the carrots. Melt the ghee in a heavy kadhai and stir in the carrots. Scrape the base as you stir.",
      dadi_tip:
        "Use the coarse side of the grater so each strand holds its shape.",
      linked_cue_ids: ["ghee", "color"],
      checkpoint: checkpoint(
        "color",
        38,
        "Ready for milk",
        "Glossy strands have shrunk by a third.",
        "The raw smell gives way to sweetness.",
        "Pale, stiff carrots need longer.",
      ),
    },
    {
      step_number: 2,
      title: "Reduce the milk",
      start_sec: 42,
      end_sec: 90,
      heat_level: "Medium-Low",
      estimated_duration_min: 25,
      instruction:
        "Pour in the milk. Bring to a gentle simmer and stir often, folding the milk solids back in from the sides.",
      dadi_tip: "Run a flat spoon around the corners of the pan.",
      linked_cue_ids: [],
      checkpoint: checkpoint(
        "milk",
        86,
        "Milk absorbed",
        "A spoon trail stays clear for a second.",
        "Bubbling slows to soft pops.",
        "Sugar added too early leaves a watery pudding.",
      ),
    },
    {
      step_number: 3,
      title: "Sweeten and perfume",
      start_sec: 90,
      end_sec: 120,
      heat_level: "Medium-Low",
      estimated_duration_min: 10,
      instruction:
        "Stir in sugar and cook off the liquid it releases. Crush the cardamom seeds and stir in a pinch.",
      dadi_tip: "Taste a cooled spoonful before adding more sugar.",
      linked_cue_ids: ["sugar", "spice"],
      checkpoint: checkpoint(
        "spice",
        115,
        "Syrup absorbed",
        "The carrots gather into a soft mound.",
        "Cardamom rises above the milky aroma.",
        "High heat can burn the syrup.",
      ),
    },
    {
      step_number: 4,
      title: "Finish with nuts",
      start_sec: 120,
      end_sec: 150,
      heat_level: "Low",
      estimated_duration_min: 5,
      instruction:
        "Fold slowly until ghee beads at the edges. Turn off the heat and scatter slivered almonds and pistachios on top.",
      dadi_tip: "Serve warm in small katoris.",
      linked_cue_ids: ["finish"],
      checkpoint: checkpoint(
        "finish",
        141,
        "Ghee separates",
        "Tiny gold droplets ring the red halwa.",
        "Listen for a faint sizzle.",
        "Stop before the strands become dry and chewy.",
      ),
    },
  ],
};

const stages = [
  ["UPLOADING", "Saving the kitchen video to S3."],
  ["TRANSCRIBING", "Aligning Hindi and English words with the video."],
  ["DETECTING_CUES", "Finding five phrases that need visual context."],
  ["EXTRACTING_FRAMES", "Sampling 15 frames at −1.5, 0 and +1.5 seconds."],
  ["CALIBRATING_VISION", "Matching gestures and pan texture to each phrase."],
  [
    "SYNTHESIZING_RECIPE",
    "Assembling six ingredients and four beginner steps.",
  ],
  ["COMPLETED", "Recipe saved and ready to open."],
] as const;

export function mockStatus(
  job_id: string,
  started: number,
  title: string,
): JobStatusResponse {
  const index = Math.min(6, Math.floor((Date.now() - started) / 1200));
  return {
    job_id,
    title,
    stage: stages[index][0],
    progress_percent: Math.round((index / 6) * 100),
    recipe_ready: index === 6,
    logs: stages.slice(0, index + 1).map(([stage, message], i) => ({
      stage,
      message,
      timestamp_iso: new Date(started + i * 1200).toISOString(),
      duration_ms: i < index ? 1200 : null,
    })),
  };
}
