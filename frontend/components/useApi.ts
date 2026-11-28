"use client";

import { useEffect, useState } from "react";
import { ApiError, getJson } from "@/lib/api";

export type ApiState<T> = {
  data?: T;
  error?: ApiError;
  loading: boolean;
};

/**
 * Fetch `path` and refetch when it (or `reloadKey`) changes. Keeps the
 * previous data while a refetch is in flight so charts can hold their last
 * render (dimmed) instead of flashing a skeleton.
 */
export function useApi<T>(path: string | null, reloadKey = 0): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>({ loading: path != null });

  useEffect(() => {
    if (path == null) return;
    const ac = new AbortController();
    // Mark loading asynchronously so we never set state synchronously in the effect body.
    Promise.resolve().then(() => {
      if (!ac.signal.aborted) setState((s) => ({ ...s, loading: true }));
    });
    getJson<T>(path, ac.signal)
      .then((data) => setState({ data, loading: false }))
      .catch((err: Error) => {
        if (err.name === "AbortError") return;
        setState((s) => ({
          data: s.data,
          loading: false,
          error: err instanceof ApiError ? err : new ApiError(0, err.message),
        }));
      });
    return () => ac.abort();
  }, [path, reloadKey]);

  return state;
}
