"use client";

import { useId, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { deleteRecipe } from "@/lib/api";

export default function DeleteRecipeButton({
  jobId,
  name,
  onDeleted,
  compact = false,
}: {
  jobId: string;
  name: string;
  onDeleted: () => void;
  compact?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function confirmDelete() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await deleteRecipe(jobId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn’t delete this recipe. Please retry.");
      setBusy(false);
      return;
    }
    dialog.current?.close();
    onDeleted();
  }

  return (
    <>
      <button
        type="button"
        className="delete-recipe"
        aria-label={`Delete ${name}`}
        aria-haspopup="dialog"
        title="Delete recipe"
        disabled={busy}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setError("");
          dialog.current?.showModal();
        }}
      >
        <Trash2 size={17} aria-hidden="true" />
        {!compact && "Delete"}
      </button>
      <dialog
        ref={dialog}
        className="delete-dialog panel"
        aria-labelledby={title}
        onCancel={(e) => {
          if (busy) e.preventDefault();
        }}
      >
        <h2 id={title}>Delete {name}?</h2>
        <p>This will remove the recipe, its video, and saved frames. This can’t be undone.</p>
        {error && <div className="error mt-3" role="alert">{error}</div>}
        <div className="mt-6 flex flex-wrap items-center justify-end gap-5">
          <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>
            Cancel
          </button>
          <button type="button" className="primary" disabled={busy} onClick={confirmDelete}>
            {busy ? "Deleting…" : "Delete recipe"}
          </button>
        </div>
      </dialog>
    </>
  );
}
