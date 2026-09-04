export const DEFAULT_WINDOW_BOUNDS = Object.freeze({ width: 1440, height: 900 });
export const MIN_WINDOW_BOUNDS = Object.freeze({ width: 1100, height: 720 });

export function restoreWindowBounds(saved, workAreas, fallback = DEFAULT_WINDOW_BOUNDS) {
  const validSaved = normalizeBounds(saved);
  const validAreas = Array.isArray(workAreas) ? workAreas.map(normalizeBounds).filter(Boolean) : [];
  if (validSaved) {
    const visibleArea = validAreas.find((area) => intersects(validSaved, area));
    if (visibleArea) return fitWithinWorkArea(validSaved, visibleArea);
  }

  const primary = validAreas[0];
  if (!primary) return { ...fallback };
  const width = Math.min(Math.max(fallback.width, MIN_WINDOW_BOUNDS.width), primary.width);
  const height = Math.min(Math.max(fallback.height, MIN_WINDOW_BOUNDS.height), primary.height);
  return {
    x: Math.round(primary.x + (primary.width - width) / 2),
    y: Math.round(primary.y + (primary.height - height) / 2),
    width,
    height,
  };
}

function fitWithinWorkArea(bounds, area) {
  const width = Math.min(bounds.width, area.width);
  const height = Math.min(bounds.height, area.height);
  return {
    x: Math.min(Math.max(bounds.x, area.x), area.x + area.width - width),
    y: Math.min(Math.max(bounds.y, area.y), area.y + area.height - height),
    width,
    height,
  };
}

export function normalizeBounds(value) {
  if (!value || typeof value !== "object") return null;
  const width = finiteNumber(value.width);
  const height = finiteNumber(value.height);
  const x = finiteNumber(value.x);
  const y = finiteNumber(value.y);
  if (width == null || height == null || width < 400 || height < 300) return null;
  return {
    ...(x == null || y == null ? {} : { x, y }),
    width,
    height,
  };
}

function finiteNumber(value) {
  return typeof value === "number" && Number.isFinite(value) ? Math.round(value) : null;
}

function intersects(bounds, area) {
  if (bounds.x == null || bounds.y == null || area.x == null || area.y == null) return false;
  const overlapWidth = Math.min(bounds.x + bounds.width, area.x + area.width) - Math.max(bounds.x, area.x);
  const overlapHeight = Math.min(bounds.y + bounds.height, area.y + area.height) - Math.max(bounds.y, area.y);
  return overlapWidth >= 80 && overlapHeight >= 80;
}
