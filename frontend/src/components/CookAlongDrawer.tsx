"use client";

import { useState, useRef, useEffect } from "react";
import { MessageCircle, Play, Send, X } from "lucide-react";
import { askCookAlong } from "@/lib/api";
import type { AskResponse, RecipeArtifact } from "@/types/recipe";
import { clock, type Seek } from "@/lib/recipeDisplay";

const prompts = [
  "Can I use jaggery instead of sugar?",
  "My halwa still looks watery",
  "How do I know ghee has separated?",
];
type Message = {
  question: string;
  step: number;
  response?: AskResponse;
  error?: string;
};

export default function CookAlongDrawer({
  recipe,
  seek,
  current,
}: {
  recipe: RecipeArtifact;
  seek: Seek;
  current: number;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const [floating, setFloating] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [step, setStep] = useState(current);
  const last = messages.at(-1);
  const busy = !!last && !last.response && !last.error;
  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => setFloating(!entry.isIntersecting),
      { rootMargin: "-76px 0px 0px" },
    );
    observer.observe(trigger.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages]);

  async function ask(input: string) {
    const question = input.trim();
    if (!question || busy) return;
    const message = { question, step };
    setText("");
    setMessages((old) => [...old, message]);
    try {
      const response = await askCookAlong(recipe.job_id, question, step);
      setMessages((old) => [...old.slice(0, -1), { ...message, response }]);
    } catch (err) {
      setMessages((old) => [
        ...old.slice(0, -1),
        {
          ...message,
          error: err instanceof Error ? err.message : "Couldn’t get an answer.",
        },
      ]);
    }
  }
  function open() {
    setStep(current);
    dialog.current?.showModal();
  }
  const label = (
    <>
      <MessageCircle size={19} />
      Ask Cook-Along
    </>
  );
  return (
    <>
      <button className="primary ask" ref={trigger} onClick={open}>
        {label}
      </button>
      {floating && (
        <button className="primary ask floating" onClick={open}>
          {label}
        </button>
      )}
      <dialog className="drawer" ref={dialog} aria-labelledby="chat-title">
        <div className="flex items-center justify-between gap-3">
          <h2 id="chat-title">Ask Cook-Along</h2>
          <button
            onClick={() => dialog.current?.close()}
            aria-label="Close Cook-Along"
          >
            <X />
          </button>
        </div>
        <label>
          Cooking step
          <select
            value={step}
            onChange={(e) => setStep(Number(e.target.value))}
          >
            {recipe.steps.map((s) => (
              <option key={s.step_number} value={s.step_number}>
                {s.step_number}. {s.title}
              </option>
            ))}
          </select>
        </label>
        <div ref={log} className="chat" role="log">
          <p>Ask about {recipe.dish_name}, or try a question below.</p>
          <div className="prompts">
            {(/halwa/i.test(recipe.dish_name)
              ? prompts
              : [
                  "What should I look for?",
                  "What heat should I use?",
                  "When is this step done?",
                ]
            ).map((q) => (
              <button key={q} disabled={busy} onClick={() => ask(q)}>
                {q}
              </button>
            ))}
          </div>
          {messages.map((m, i) => (
            <div key={i}>
              <p className="question">
                <small>Step {m.step}</small>
                <br />
                {m.question}
              </p>
              <div className="answer">
                {m.response ? (
                  <>
                    {m.response.answer}
                    {m.response.referenced_timestamp_sec != null && (
                      <button
                        className="stamp mt-3"
                        onClick={() => {
                          dialog.current?.close();
                          seek(m.response!.referenced_timestamp_sec);
                        }}
                      >
                        <Play size={13} />
                        Watch at{" "}
                        {clock(m.response.referenced_timestamp_sec, true)}
                      </button>
                    )}
                  </>
                ) : m.error ? (
                  <p role="alert">
                    {m.error}{" "}
                    <button
                      className="text-link"
                      onClick={() => {
                        setText(m.question);
                        setStep(m.step);
                      }}
                    >
                      Edit and retry
                    </button>
                  </p>
                ) : (
                  "Checking the recipe…"
                )}
              </div>
            </div>
          ))}
        </div>
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            ask(text);
          }}
        >
          <input
            placeholder="Ask about this step…"
            aria-label="Question"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <button
            className="primary"
            disabled={busy || !text.trim()}
            aria-label="Send question"
          >
            <Send size={19} />
          </button>
        </form>
      </dialog>
    </>
  );
}
