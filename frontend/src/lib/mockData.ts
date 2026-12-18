import type {
  AndaazCue,
  JobStatusResponse,
  RecipeArtifact,
  VisualCheckpoint,
} from "@/types/recipe";

export const kitchenScenes = [
  "/kitchen-ghee.webp",
  "/kitchen-milk.webp",
  "/kitchen-sugar.webp",
  "/kitchen-finish.webp",
];

// Each shot specifies the preview source, zoom and focal point in percent.
type Shot = [src: string, zoom: number, x: number, y: number];
const [ghee, milk, sugar, finish] = kitchenScenes;
const shots: Record<string, Shot[]> = {
  ghee: [
    [ghee, 1.18, 30, 40],
    [ghee, 1.85, 43, 70],
    [ghee, 1.55, 56, 96],
  ],
  color: [
    [ghee, 1.9, 92, 92],
    [milk, 1.7, 60, 90],
    [milk, 1.23, 40, 70],
  ],
  sugar: [
    [sugar, 1.2, 20, 15],
    [sugar, 1.7, 39, 45],
    [sugar, 1.95, 48, 84],
  ],
  spice: [
    [sugar, 1.8, 98, 90],
    [finish, 1.75, 42, 74],
    [finish, 1.32, 74, 45],
  ],
  finish: [
    [finish, 1.6, 14, 46],
    [finish, 1.9, 86, 65],
    ["/halwa.png", 1.12, 44, 55],
  ],
};
const checkpoints: Record<string, Shot> = {
  color: [milk, 1.85, 32, 95],
  milk: [milk, 1.35, 55, 58],
  spice: [finish, 1.5, 58, 90],
  finish: [finish, 1.25, 85, 50],
};

// A fragment keeps each crop identifiable without requesting another file.
function frame([src, zoom, x, y]: Shot = ["/halwa.png", 1, 50, 50]) {
  return `${src}#crop=${zoom},${x},${y}`;
}

function cue(data: Omit<AndaazCue, "frames" | "user_confirmed">): AndaazCue {
  return {
    ...data,
    target_ingredient: data.category === "quantity" ? data.ingredient_or_target : null,
    user_confirmed: false,
    frames: ["before (-1.5s)", "exact (0.0s)", "after (+1.5s)"].map(
      (offset_label, i) => ({
        offset_label,
        timestamp_sec: data.timestamp_sec + (i - 1) * 1.5,
        s3_key: `frames/demo-gajar-halwa/${data.cue_id}-${i}.jpg`,
        presigned_url: frame(shots[data.cue_id]?.[i]),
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
    frame_presigned_url: frame(checkpoints[key]),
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
  transcript: [
    {
      "start": 12,
      "end": 16,
      "text": "Add a little ghee to the pan.",
      "original_text": "Kadhai mein thoda sa desi ghee daal do",
      "translated_text": "Add a little ghee to the pan."
    },
    {
      "start": 38,
      "end": 42,
      "text": "Saute until the colour changes.",
      "original_text": "Bhuno jab tak rang badal jaye",
      "translated_text": "Saute until the colour changes."
    },
    {
      "start": 96,
      "end": 100,
      "text": "Now add sugar by feel.",
      "original_text": "Ab andaze se cheeni daalo",
      "translated_text": "Now add sugar by feel."
    },
    {
      "start": 115,
      "end": 119,
      "text": "Just a pinch of cardamom.",
      "original_text": "Bas ek chutki elaichi",
      "translated_text": "Just a pinch of cardamom."
    },
    {
      "start": 141,
      "end": 145,
      "text": "Turn off the heat when the ghee separates.",
      "original_text": "Jab ghee chhod de, gas band kar do",
      "translated_text": "Turn off the heat when the ghee separates."
    }
  ],
  ingredients: [
    {
      name: "Red carrots",
      dadi_phrase: "Half a kilo of red carrots",
      calibrated_quantity: "500 g, grated",
      base_amount: 500,
      unit: "g",
      confidence: "high",
    },
    {
      name: "Ghee",
      dadi_phrase: "A little ghee",
      calibrated_quantity: "1½ tbsp (22 ml)",
      base_amount: 1.5,
      unit: "tbsp",
      cue_id: "ghee",
      confidence: "high",
    },
    {
      name: "Whole milk",
      dadi_phrase: "Half a litre of milk",
      calibrated_quantity: "500 ml",
      base_amount: 500,
      unit: "ml",
      confidence: "high",
    },
    {
      name: "Sugar",
      dadi_phrase: "Sugar by feel",
      calibrated_quantity: "½ cup (100 g)",
      base_amount: 100,
      unit: "g",
      cue_id: "sugar",
      confidence: "medium",
    },
    {
      name: "Ground green cardamom",
      dadi_phrase: "A pinch of cardamom",
      calibrated_quantity: "⅛ tsp",
      base_amount: 0.125,
      unit: "tsp",
      cue_id: "spice",
      confidence: "low",
    },
    {
      name: "Almonds and pistachios",
      dadi_phrase: "Two spoonfuls of nuts",
      calibrated_quantity: "2 tbsp, slivered",
      base_amount: 2,
      unit: "tbsp",
      confidence: "high",
    },
  ],
  cues: [
    cue({
      cue_id: "ghee",
      category: "quantity",
      timestamp_sec: 12,
      spoken_phrase_original: "Add a little ghee to the pan.",
      spoken_phrase_english: "Add a little ghee to the pan.",
      vague_term: "a little",
      ingredient_or_target: "Ghee",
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
      spoken_phrase_original: "Saute until the colour changes.",
      spoken_phrase_english: "Saute until the colour changes.",
      vague_term: "colour changes",
      ingredient_or_target: "Carrots",
      visual_observation:
        "The shreds soften and lose about a third of their volume.",
      calibrated_value: "Glossy, deep orange carrots",
      confidence: "high",
    }),
    cue({
      cue_id: "sugar",
      category: "quantity",
      timestamp_sec: 96,
      spoken_phrase_original: "Now add sugar by feel.",
      spoken_phrase_english: "Now add sugar by feel.",
      vague_term: "by feel",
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
      category: "quantity",
      timestamp_sec: 115,
      spoken_phrase_original: "Just a pinch of cardamom.",
      spoken_phrase_english: "Just a pinch of cardamom.",
      vague_term: "a pinch",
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
      spoken_phrase_original: "Turn off the heat when the ghee separates.",
      spoken_phrase_english: "Turn off the heat when the ghee separates.",
      vague_term: "ghee separates",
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
