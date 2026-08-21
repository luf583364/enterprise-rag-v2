import type {
  WorkspaceRouteRequest,
  WorkspaceRouteResponse,
} from "@shared/workspace-routing";

export interface WorkspaceRouteOptions {
  apiKey?: string;
  signal?: AbortSignal;
}

export async function routeWorkspaceTurn(
  request: WorkspaceRouteRequest,
  options: WorkspaceRouteOptions = {},
): Promise<WorkspaceRouteResponse> {
  const response = await fetch("/api/workspace/route", {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
    },
    body: JSON.stringify(request),
    signal: options.signal,
  });
  if (!response.ok) {
    throw new Error(await response.text());
  }
  return (await response.json()) as WorkspaceRouteResponse;
}
