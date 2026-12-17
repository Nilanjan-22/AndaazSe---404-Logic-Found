"use client";

import type { RecipeArtifact } from "@/types/recipe";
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

export default function IngredientScaler({
  recipe,
  servings,
  change,
  seek,
}: {
  recipe: RecipeArtifact;
  servings: number;
  change: (n: number) => void;
  seek: Seek;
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
        {recipe.ingredients.map((item, i) => {
          const cue = recipe.cues.find((c) => c.cue_id === item.cue_id);
          const amount = cue?.user_override_value
            ? scaleEdit(cue.user_override_value, ratio, recipe.servings_base)
            : item.base_amount != null && ratio !== 1
              ? [quantity(item.base_amount * ratio), item.unit]
                  .filter(Boolean)
                  .join(" ") +
                (item.calibrated_quantity.match(/,.*$/)?.[0] ?? "")
              : item.calibrated_quantity;
          return (
            <li key={i}>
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
              </div>
              <strong>{amount}</strong>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
