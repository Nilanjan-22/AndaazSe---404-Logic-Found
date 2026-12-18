"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { ArrowLeft, Clock3, Users, AudioLines } from "lucide-react";
import { getRecipe, listRecipes, mockMode } from "@/lib/api";
import { activeCue, type Seek } from "@/lib/recipeDisplay";
import type { RecipeArtifact } from "@/types/recipe";
import VideoPlayerSync from "@/components/VideoPlayerSync";
import AndaazDecoderPanel from "@/components/AndaazDecoderPanel";
import IngredientScaler from "@/components/IngredientScaler";
import RecipeSteps from "@/components/RecipeSteps";
import CookAlongDrawer from "@/components/CookAlongDrawer";
import DeleteRecipeButton from "@/components/DeleteRecipeButton";
import "./workspace.css";

function Workspace({
  initial,
  cook,
}: {
  initial: RecipeArtifact;
  cook?: string | null;
}) {
  const router = useRouter();
  const [recipe, setRecipe] = useState(initial);
  const [servings, setServings] = useState(recipe.servings_base);
  const [time, setTime] = useState(0);
  const player = useRef<Seek>(null);
  const seek: Seek = (t) => player.current?.(t);
  const { cues, steps } = recipe;
  const current = steps.findLast((s) => s.start_sec <= time)?.step_number ?? 1;
  const verified = cues.filter((c) => c.user_confirmed).length;
  const uncertain = cues.filter(
    (c) => c.confidence === "low" && !c.user_confirmed,
  ).length;
  return (
    <>
      <div className="recipe-head">
        <div>
          <h1>{recipe.dish_name}</h1>
          <p>{cook ? "By " + cook : recipe.subtitle}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <CookAlongDrawer recipe={recipe} seek={seek} current={current} />
          <DeleteRecipeButton
            name={recipe.dish_name}
            jobId={recipe.job_id}
            onDeleted={() => router.replace("/")}
          />
        </div>
      </div>
      <div className="summary-bar">
        <span>
          <Clock3 />
          {recipe.total_time_min} min
        </span>
        <a href="#ingredients">
          <Users />
          Serves {servings}
        </a>
        <a href="#decoder">
          <AudioLines />
          {cues.length} decoded cues
        </a>
        {!!verified && (
          <span className="text-cardamom">{verified} verified by you</span>
        )}
        {!!uncertain && (
          <span className="text-terracotta">{uncertain} to confirm</span>
        )}
        <a href="#steps" className="text-link">
          {steps.length} steps ↓
        </a>
      </div>
      <div className="workspace-grid">
        <VideoPlayerSync
          recipe={recipe}
          ref={player}
          time={time}
          onTime={setTime}
        />
        <div className="recipe-sections">
          <AndaazDecoderPanel
            id={recipe.job_id}
            cues={cues}
            active={activeCue(cues, time)}
            seek={seek}
            update={setRecipe}
          />
          <IngredientScaler
            recipe={recipe}
            servings={servings}
            change={setServings}
            seek={seek}
          />
          <RecipeSteps steps={steps} seek={seek} />
        </div>
      </div>
    </>
  );
}

function LoadRecipe({ id }: { id: string }) {
  const [recipe, setRecipe] = useState<RecipeArtifact>();
  const [cook, setCook] = useState<string | null | undefined>(
    mockMode ? "Dadi" : undefined,
  );
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    // Cook attribution is optional and lives on the gallery summary.
    if (!mockMode) {
      listRecipes()
        .then((items) => {
          if (active)
            setCook(items.find((item) => item.job_id === id)?.cook_name);
        })
        .catch(() => {
          /* The recipe subtitle remains available. */
        });
    }
    getRecipe(id)
      .then((result) => {
        if (active) setRecipe(result);
      })
      .catch((err) => {
        if (active) setError(err.message);
      });
    return () => {
      active = false;
    };
  }, [id, attempt]);
  return (
    <main className="wrap workspace">
      <Link href="/#recipes" className="inline-action">
        <ArrowLeft size={16} />
        Back to recipes
      </Link>
      {error ? (
        <div className="error mt-6" role="alert">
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
        </div>
      ) : recipe ? (
        <Workspace initial={recipe} cook={cook} />
      ) : (
        <p className="my-8" role="status">
          Loading recipe…
        </p>
      )}
    </main>
  );
}

function Recipe() {
  const { id } = useParams<{ id: string }>();
  return <LoadRecipe key={id} id={id} />;
}
export default function RecipePage() {
  return (
    <Suspense fallback={<main className="sheet">Opening recipe…</main>}>
      <Recipe />
    </Suspense>
  );
}
