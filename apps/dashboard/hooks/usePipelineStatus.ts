"use client";

import { useState } from "react";
import useSWR from "swr";
import { swrFetcher } from "@/lib/api";
import type { PipelineStatusResponse } from "@/lib/types";

/**
 * Hook to fetch pipeline status for an episode
 * Supports polling when pipeline is running
 */
export function usePipelineStatus(episodeId: string | null) {
  const [pollUntil, setPollUntil] = useState(0);
  const { data, error, isLoading, mutate } = useSWR<PipelineStatusResponse>(
    episodeId ? `/pipeline/episodes/${episodeId}/status` : null,
    swrFetcher,
    {
      // Allow for queue latency when the first post-trigger read has no child jobs yet.
      refreshInterval: (latest) =>
        latest?.active_jobs?.length || Date.now() < pollUntil ? 3000 : 0,
      revalidateOnFocus: true,
      dedupingInterval: 1000,
    },
  );

  // Determine if pipeline is currently running
  const isRunning = data?.active_jobs && data.active_jobs.length > 0;

  return {
    watchDispatch: () => setPollUntil(Date.now() + 12_000),
    status: data,
    isLoading,
    isError: !!error,
    error,
    isRunning,
    mutate,
  };
}
