import type {
  DemoPayload,
  GraphSnapshot,
  ReportPayload,
  ReviewSnapshot,
  WorkbenchData,
} from "../types/api";

async function fetchJson<T>(path: string): Promise<T> {
  const response = await fetch(path, {
    headers: {
      Accept: "application/json",
    },
  });
  if (!response.ok) {
    throw new Error(`Request failed for ${path}: ${response.status}`);
  }
  return (await response.json()) as T;
}

export async function loadWorkbenchData(): Promise<WorkbenchData> {
  const [demo, review, graph, report] = await Promise.all([
    fetchJson<DemoPayload>("/api/demo"),
    fetchJson<ReviewSnapshot>("/api/review"),
    fetchJson<GraphSnapshot>("/api/graph-snapshot"),
    fetchJson<ReportPayload>("/api/report"),
  ]);
  return { demo, review, graph, report };
}
