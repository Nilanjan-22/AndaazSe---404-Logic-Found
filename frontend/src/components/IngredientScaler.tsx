"use client";

import { useState } from "react";
import { Pencil } from "lucide-react";
import { readLocal, saveLocal, updateIngredientOverride } from "@/lib/api";
import type { CalibratedIngredient, RecipeArtifact } from "@/types/recipe";
import type { Seek } from "@/lib/recipeDisplay";

const fractions: Record<string, number> = {
  "⅛": 1 / 8,
  "¼": 1 / 4,
  "⅓": 1 / 3,
  "⅜": 3 / 8,
  "½": 1 / 2,
  "⅝": 5 / 8,
  "⅔": 2 / 3,
  "¾": 3 / 4,
  "⅞": 7 / 8,
};
export function quantity(amount: number) {
  const whole = Math.floor(amount);
  const part = amount - whole;
  if (!part) return String(whole);
  const symbol = Object.keys(fractions).find(
    (key) => Math.abs(fractions[key] - part) < 0.0001,
  );
  if (symbol) return (whole || "") + symbol;
  if (Number.isInteger(part * 16))
    return (whole ? whole + " " : "") + part * 16 + "/16";
  return String(Number(amount.toFixed(3)));
}

export function scaleEdit(value: string, ratio: number, base: number) {
  if (ratio === 1) return value;
  const match = value.match(
    /^(?:(\d+)\s+)?(?:(\d+)\/(\d+)|(\d*\.?\d+)?\s*([⅛¼⅓⅜½⅝⅔¾⅞])?)\s*(kg|g|ml|l|tbsp|tsp|cups?|teaspoons?|tablespoons?)\b(?:\s*\([^)]*\))?$/i,
  );
  if (match) {
    const amount =
      Number(match[1] || 0) +
      (match[2]
        ? Number(match[2]) / Number(match[3])
        : Number(match[4] || 0) + (fractions[match[5]] || 0));
    if (amount > 0 && Number.isFinite(amount))
      return quantity(amount * ratio) + " " + match[6];
  }
  return value + " (for " + base + ")";
}

function IngredientRow({
  recipe,
  item,
  index,
  servings,
  ratio,
  seek,
  update,
}: {
  recipe: RecipeArtifact;
  item: CalibratedIngredient;
  index: number;
  servings: number;
  ratio: number;
  seek: Seek;
  update: (recipe: RecipeArtifact) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const noteKey = "ing-notes/" + recipe.job_id + "/" + index;
  const [note, setNote] = useState(() => readLocal(noteKey));

  const cue = recipe.cues.find((c) => c.cue_id === item.cue_id);
  const numeric = item.quantity ?? item.base_amount;
  const display = item.display_quantity ?? item.calibrated_quantity;
  const amount =
    numeric != null && ratio !== 1
      ? [quantity(numeric * ratio), item.unit].filter(Boolean).join(" ") +
        (display.match(/,.*$/)?.[0] ?? "")
      : display;

  async function save(form: FormData) {
    const next = String(form.get("amount")).trim();
    if (!next) {
      setError("Enter a value before saving.");
      return;
    }
    setPending(true);
    setError("");
    try {
      const result = await updateIngredientOverride(recipe.job_id, index, next);
      const text = String(form.get("note")).trim();
      saveLocal(noteKey, text);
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
    <li>
      <div className="ingredient-row">
        <div>
          {item.name}
          {cue && (
            <button
              className="origin"
              onClick={() => seek(cue.timestamp_sec)}
            >
              from “{item.dadi_phrase}”
            </button>
          )}
          {note && <p className="mt-1 text-xs italic">Your note · {note}</p>}
        </div>
        <div className="ingredient-value">
          <strong>{amount}</strong>
          {!editing && (
            <button
              type="button"
              className="inline-action ingredient-adjust"
              aria-label={"Adjust value for " + item.name}
              onClick={() => {
                setEditing(true);
                setError("");
              }}
            >
              <Pencil size={13} />
              Adjust
            </button>
          )}
        </div>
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
            Adjusting: {item.name}
            {servings !== recipe.servings_base
              ? ` (base recipe · serves ${recipe.servings_base})`
              : ""}
            <input
              required
              name="amount"
              defaultValue={display}
              placeholder="e.g. 1 tbsp, 1/2 tsp, 2 whole, to taste"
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
    </li>
  );
}

export default function IngredientScaler({
  recipe,
  servings,
  change,
  seek,
  update,
}: {
  recipe: RecipeArtifact;
  servings: number;
  change: (n: number) => void;
  seek: Seek;
  update: (recipe: RecipeArtifact) => void;
}) {
  const ratio = servings / recipe.servings_base;
  return (
    <section className="panel ingredients" id="ingredients">
      <h2>Calibrated ingredients</h2>
      <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
        Servings
        {[2, 4, 6, 8].map((n) => (
          <button
            key={n}
            aria-pressed={n === servings}
            onClick={() => change(n)}
          >
            {n}
          </button>
        ))}
      </div>
      <ul>
        {recipe.ingredients.map((item, i) => (
          <IngredientRow
            key={i}
            recipe={recipe}
            item={item}
            index={i}
            servings={servings}
            ratio={ratio}
            seek={seek}
            update={update}
          />
        ))}
      </ul>
    </section>
  );
}