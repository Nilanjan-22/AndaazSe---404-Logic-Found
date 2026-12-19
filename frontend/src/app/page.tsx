"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Clock3,
  CloudUpload,
  Film,
  Flower2,
  Play,
  Sparkles,
  X,
} from "lucide-react";
import { listRecipes, mockMode, startDemo, uploadVideo } from "@/lib/api";
import type { RecipeSummary } from "@/types/recipe";
import DeleteRecipeButton from "@/components/DeleteRecipeButton";

const MAX_VIDEO_MINUTES = 10;

function Gallery({ onUpload }: { onUpload: () => void }) {
  const [recipes, setRecipes] = useState<RecipeSummary[]>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    listRecipes()
      .then((data) => {
        if (active) setRecipes(data);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [attempt]);

  return (
    <section id="recipes" className="gallery scroll-mt-24">
      <h2>
        <BookOpen />
        Decoded Family Recipes
      </h2>
      {failed ? (
        <p role="alert">
          Couldn’t load recipes.{" "}
          <button
            className="text-link"
            onClick={() => {
              setFailed(false);
              retry(attempt + 1);
            }}
          >
            Try again
          </button>
        </p>
      ) : !recipes ? (
        <p>Loading recipes…</p>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {recipes.map((recipe) => (
            <div className="recipe-card" key={recipe.job_id}>
              <Link
                href={"/recipes/" + encodeURIComponent(recipe.job_id)}
                className="panel recipe-link"
              >
                {recipe.job_id === "demo-gajar-halwa" && (
                  <Image src="/halwa.png" alt="" width={96} height={96} />
                )}
                <div>
                  <h3>{recipe.dish_name}</h3>
                  {recipe.cook_name && <span>By {recipe.cook_name}</span>}
                  <span className="flex flex-wrap items-center gap-x-2">
                    <Clock3 size={15} />
                    {recipe.total_time_min} min
                    {recipe.cue_count != null && (
                      <span>
                        · {recipe.cue_count} decoded{" "}
                        {recipe.cue_count === 1 ? "cue" : "cues"}
                      </span>
                    )}
                  </span>
                </div>
              </Link>
              <DeleteRecipeButton
                compact
                jobId={recipe.job_id}
                name={recipe.dish_name}
                onDeleted={() => setRecipes((items) =>
                  items?.filter((item) => item.job_id !== recipe.job_id)
                )}
              />
            </div>
          ))}
          <button type="button" className="upload-another" onClick={onUpload}>
            <CloudUpload size={22} />
            {recipes.length
              ? "Upload another family recipe"
              : "Upload your first family recipe"}
          </button>
        </div>
      )}
    </section>
  );
}

export default function Home() {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const dropzone = useRef<HTMLDivElement>(null);
  const [video, setVideo] = useState<{ file: File; url: string }>();
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<"upload" | "demo">();
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");

  useEffect(
    () => () => {
      if (video) URL.revokeObjectURL(video.url);
    },
    [video],
  );

  useEffect(() => {
    const resetUpload = () => {
      setBusy(undefined);
      setProgress(0);
    };
    resetUpload();
    window.addEventListener("pageshow", resetUpload);
    window.addEventListener("popstate", resetUpload);
    return () => {
      window.removeEventListener("pageshow", resetUpload);
      window.removeEventListener("popstate", resetUpload);
      resetUpload();
    };
  }, []);

  function choose(file?: File) {
    if (!file || busy) return;
    setError("");
    if (!/\.(mp4|mov)$/i.test(file.name) || !file.size) {
      setVideo(undefined);
      setError("Choose a non-empty MP4 or MOV video.");
      return;
    }
    setVideo({ file, url: URL.createObjectURL(file) });
  }

  async function begin(form?: FormData) {
    if (busy || (form && !video)) return;
    setBusy(form ? "upload" : "demo");
    setProgress(0);
    setError("");
    try {
      const job =
        form && video
          ? await uploadVideo(
              video.file,
              String(form.get("dish_hint")).trim(),
              String(form.get("cook_name")).trim(),
              setProgress,
            )
          : await startDemo(mockMode);
      router.push("/jobs/" + encodeURIComponent(job.job_id));
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Couldn’t start decoding. Please try again.",
      );
      setBusy(undefined);
    }
  }

  return (
    <main className="wrap">
      <section className="intro">
        <div className="ornament">
          <Flower2 size={23} />
        </div>
        <h1>
          From <em>“thoda sa”</em> to a recipe.
        </h1>
        <p>
          Andaaz Se pairs Dadi’s Hinglish instructions with her hand gestures to
          turn family cooking videos into measured, beginner-friendly recipes.
        </p>
      </section>
      {error && (
        <p className="error mb-4" role="alert">
          {error}
        </p>
      )}
      <div className="grid gap-6 md:grid-cols-2">
        <form
          className="panel upload"
          onSubmit={(e) => {
            e.preventDefault();
            begin(new FormData(e.currentTarget));
          }}
        >
          <h2>Upload a cooking video</h2>
          <div
            className={"drop " + (dragging ? "dragging" : "")}
            ref={dropzone}
            tabIndex={-1}
            role="group"
            aria-label="Cooking video upload"
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              choose(e.dataTransfer.files[0]);
            }}
          >
            <input
              hidden
              ref={input}
              type="file"
              accept=".mp4,.mov,video/mp4,video/quicktime"
              onChange={(e) => {
                choose(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            {video ? (
              <>
                <video
                  key={video.url}
                  src={video.url}
                  controls
                  preload="metadata"
                  className="h-28 w-full"
                  aria-label="Selected video preview"
                  onLoadedMetadata={(event) => {
                    if (event.currentTarget.duration > MAX_VIDEO_MINUTES * 60) {
                      setVideo(undefined);
                      setError(`Choose a video up to ${MAX_VIDEO_MINUTES} minutes long.`);
                    }
                  }}
                />
                <div className="flex w-full items-center gap-2 p-2 text-xs">
                  <Film size={16} />
                  <span className="min-w-0 truncate">{video.file.name}</span>
                  <button
                    type="button"
                    disabled={!!busy}
                    aria-label="Remove video"
                    className="ml-auto"
                    onClick={() => setVideo(undefined)}
                  >
                    <X size={18} />
                  </button>
                </div>
              </>
            ) : (
              <button
                type="button"
                className="browse"
                disabled={!!busy}
                onClick={() => input.current?.click()}
              >
                <span className="upload-icon">
                  <CloudUpload size={27} />
                </span>
                <strong>
                  Drop your video here or{" "}
                  <span className="text-link">browse</span>
                </strong>
                <span>MP4 or MOV · Up to {MAX_VIDEO_MINUTES} minutes</span>
              </button>
            )}
          </div>
          <div className="grid grid-cols-2 gap-4">
            <label>
              Dish name <small>(optional)</small>
              <input
                name="dish_hint"
                placeholder="Gajar Ka Halwa"
                disabled={!!busy}
              />
            </label>
            <label>
              Cook’s name <small>(optional)</small>
              <input name="cook_name" placeholder="Dadi" disabled={!!busy} />
            </label>
          </div>
          <button className="primary" disabled={!video || !!busy}>
            <Sparkles size={18} />
            {busy === "upload" ? `Uploading ${progress}%` : "Decode my recipe"}
            <ArrowRight size={18} />
          </button>
          {busy === "upload" && (
            <progress aria-label="Video upload" value={progress} max={100} />
          )}
        </form>
        <button
          className="demo"
          disabled={!!busy}
          onClick={() => begin()}
          aria-label="Try Dadi's Gajar Ka Halwa Demo"
        >
          <Image
            src="/halwa.png"
            alt=""
            fill
            priority
            sizes="(max-width: 767px) 100vw, 550px"
            className="object-cover"
          />
          <span className="sample">
            <Play size={12} fill="currentColor" />
            Sample video
          </span>
          <span className="demo-copy">
            <span className="eyebrow">From Dadi’s kitchen</span>
            <span className="demo-title">Gajar Ka Halwa</span>
            <span className="demo-action">
              <Play size={15} fill="currentColor" />
              {busy === "demo"
                ? "Starting demo…"
                : "Try Dadi’s Gajar Ka Halwa Demo"}
            </span>
          </span>
        </button>
      </div>
      <Gallery
        onUpload={() => {
          const zone = dropzone.current;
          if (!zone) return;
          const browse =
            zone.querySelector<HTMLButtonElement>(".browse:enabled");
          (browse ?? zone).focus({ preventScroll: true });
          zone.scrollIntoView({
            behavior: window.matchMedia("(prefers-reduced-motion: reduce)")
              .matches
              ? "instant"
              : "smooth",
            block: "center",
          });
        }}
      />
    </main>
  );
}
