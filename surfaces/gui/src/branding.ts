import { useSyncExternalStore } from "react";

/** Deployment brand shown in the shell (name + version label). */
export interface Branding {
  name: string;
  version: string;
}

export const DEFAULT_BRANDING: Branding = { name: "智诚工坊", version: "1.0" };

let branding: Branding = DEFAULT_BRANDING;
const listeners = new Set<() => void>();

export function getBranding(): Branding {
  return branding;
}

export function subscribeBranding(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function setBranding(next: Branding): void {
  branding = next;
  for (const listener of [...listeners]) listener();
}

/** Live brand for React components. */
export function useBranding(): Branding {
  return useSyncExternalStore(subscribeBranding, getBranding, getBranding);
}
