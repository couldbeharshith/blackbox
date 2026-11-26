"use client";

import { useEffect, useState } from "react";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/blackbox/${path}`, {
    cache: "no-store",
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  const body = await response.json();
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "Check the request and try again.";
    throw new Error(detail);
  }
  return body as T;
}

export function useLive<T>(path: string | null, interval = 8000): { data?: T; error?: string } {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path: null });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const data = await api<T>(path!, { signal: controller.signal });
        if (!controller.signal.aborted) setState({ path, data });
      } catch (error) {
        if (!controller.signal.aborted) {
          setState((previous) => ({
            path, data: previous.path === path ? previous.data : undefined, error: (error as Error).message,
          }));
        }
      } finally {
        if (!controller.signal.aborted && interval > 0) timer = setTimeout(poll, interval);
      }
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, interval]);

  return state.path === path ? state : {};
}
