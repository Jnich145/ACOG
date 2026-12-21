"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { EpisodeFailurePanel } from "@/components/episodes/EpisodeFailurePanel";

const stages = ["planning", "scripting", "metadata"];
const outputs = ["plan", "script", "metadata"];
const title = "What makes a bus arrive in pairs?";

async function snapshot(id: string) {
  // Read the parent first. A queued retry can briefly coexist with a failed episode.
  const jobs = (await api.getEpisodeJobs(id)).data;
  const parent = jobs.find((job) => job.stage === "stage_1_pipeline");
  const [episode, assets] = await Promise.all([
    api.getEpisode(id),
    api.getEpisodeAssets(id),
  ]);
  const active = parent?.status === "queued" || parent?.status === "running";
  return { episode: episode.data, jobs, assets: assets.data, active };
}

export default function Demo() {
  const mode = useSWR("runtime-mode", api.mode);
  const enabled =
    mode.data?.text_mode === "fixture" && mode.data.media_mode === "fake";
  const [id, setId] = useState("");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const {
    data,
    error: readError,
    mutate,
    isLoading,
  } = useSWR(
    enabled && id ? ["demo", id] : null,
    ([, episodeId]) => snapshot(episodeId),
    {
      refreshInterval: (latest) => (latest?.active ? 900 : 0),
      dedupingInterval: 300,
    },
  );
  const status = data?.episode.status;
  const busy = starting || isLoading || Boolean(data?.active);
  const jobs = data?.jobs.filter((job) => stages.includes(job.stage)) ?? [];
  const assets = data?.assets ?? [];

  async function start(interrupt: boolean) {
    setStarting(true);
    setError("");
    try {
      if ((await api.mode()).text_mode !== "fixture")
        throw new Error("Fixture mode required.");
      const channel = await api.createChannel({
        name: "City Lines " + crypto.randomUUID().slice(0, 8),
        niche: "Transit",
        persona: {
          name: "Alex",
          background: "Local transit writer",
          voice: "Conversational",
          values: ["clarity"],
          expertise: ["mobility"],
        },
      });
      const episode = await api.createEpisode(channel.data.id, {
        title,
        idea_brief: "Explain bus bunching with a two-stop example.",
        tags: interrupt ? ["fail-scripting-once"] : [],
      });
      await api.runFixture(episode.data.id);
      setId(episode.data.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start the run.");
    } finally {
      setStarting(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-5 text-slate-900">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
        <div className="flex items-center gap-3">
          <strong className="rounded-md bg-slate-900 px-3 py-1.5 tracking-wider text-white">
            ACOG
          </strong>
          <span className="text-sm font-medium text-slate-600">
            Stage 1 · Episode production
          </span>
        </div>
        <Link
          href="/episodes"
          className="text-sm font-semibold text-teal-800 underline underline-offset-4"
        >
          Episode history ↗
        </Link>
      </header>
      {!enabled ? (
        <p role="status">
          {mode.isLoading
            ? "Checking provider settings…"
            : "Demo unavailable. Start the fixture API and worker to run this example."}
        </p>
      ) : (
        <>
          <section className="rounded-2xl bg-slate-900 p-6 text-white sm:p-8">
            <p className="text-xs font-bold uppercase tracking-widest text-teal-300">
              Fixture mode · No provider calls
            </p>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">
              {title}
            </h1>
            <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-300">
              Run a transit episode with fixed text. Interrupt scripting once to
              see the worker recover without repeating the completed plan.
            </p>
            <div className="mt-5 flex flex-wrap gap-3">
              <button
                disabled={busy}
                onClick={() => start(false)}
                className="rounded-lg bg-teal-300 px-4 py-3 text-sm font-bold text-slate-950 hover:bg-teal-200 disabled:opacity-60"
              >
                Run all three stages
              </button>
              <button
                disabled={busy}
                onClick={() => start(true)}
                className="rounded-lg border border-slate-500 px-4 py-3 text-sm font-semibold hover:bg-slate-800 disabled:opacity-60"
              >
                Simulate a scripting failure
              </button>
            </div>
          </section>
          {(error || readError) && (
            <p role="alert" className="text-rose-800">
              {error ||
                "Could not load the episode. Check the API and try again."}
            </p>
          )}
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Pipeline status</h2>
            <span
              role="status"
              className="text-sm font-semibold text-slate-700"
            >
              {busy
                ? "Running…"
                : status === "ready"
                  ? "Ready for review"
                  : status === "failed"
                    ? "Needs a retry"
                    : "Waiting for a run"}
            </span>
          </div>
          <ol className="grid gap-3 sm:grid-cols-3">
            {stages.map((stage, i) => {
              const current = jobs.find((job) => job.stage === stage);
              const file = assets.find((asset) => asset.type === outputs[i]);
              const state = current?.status;
              return (
                <li
                  key={stage}
                  className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
                >
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-bold capitalize">
                      <span className="mr-2 font-mono text-sm text-slate-500">
                        0{i + 1}
                      </span>
                      {stage[0].toUpperCase() + stage.slice(1)}
                    </h3>
                    <span
                      className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${state === "completed" ? "bg-teal-50 text-teal-800" : state === "failed" ? "bg-rose-50 text-rose-800" : "bg-slate-100 text-slate-600"}`}
                    >
                      {state ?? "pending"}
                    </span>
                  </div>
                  <p className="mt-3 text-sm text-slate-600">
                    {file ? (
                      <a
                        className="font-medium text-teal-800 underline underline-offset-4"
                        href={api.fixtureFile(file.id)}
                      >
                        {file.type}.{i === 1 ? "md" : "json"} ·{" "}
                        {file.size_bytes} bytes ↓
                      </a>
                    ) : (
                      [
                        "Outline and hooks",
                        "Narration and cues",
                        "Titles and chapters",
                      ][i]
                    )}
                  </p>
                </li>
              );
            })}
          </ol>
          {status === "failed" && !busy && (
            <EpisodeFailurePanel
              fixture
              jobs={jobs}
              episodeId={id}
              isError={false}
              isLoading={false}
              onRetryStarted={() => void mutate()}
            />
          )}
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">Job history</h2>
              {data && (
                <Link
                  href={`/episodes/${id}`}
                  className="text-sm font-semibold text-teal-800 underline underline-offset-4"
                >
                  Inspect {assets.length}{" "}
                  {assets.length === 1 ? "artifact" : "artifacts"} ↗
                </Link>
              )}
            </div>
            {!jobs.length && (
              <p className="mt-4 text-sm text-slate-600">
                Stage attempts will appear here in execution order.
              </p>
            )}
            <ol className="mt-3 divide-y divide-slate-100">
              {[...jobs].reverse().map((job) => (
                <li
                  key={job.id}
                  className="grid grid-cols-3 items-center gap-2 py-2.5 text-sm"
                >
                  <span className="capitalize">{job.stage}</span>
                  <span
                    className={
                      job.status === "failed"
                        ? "font-semibold text-rose-700"
                        : "text-slate-700"
                    }
                  >
                    {job.status}
                  </span>
                  <span className="text-right font-mono text-xs text-slate-600">
                    {job.started_at
                      ? job.started_at.slice(11, 23) + " UTC"
                      : "Queued"}
                  </span>
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </div>
  );
}
