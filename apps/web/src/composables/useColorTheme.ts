import { readonly, ref } from "vue";

export const COLOR_THEMES = [
  { id: "original", name: "原始配色", description: "松绿与暖白", colors: ["#2f6d55", "#f7f5ef"] },
  { id: "slate", name: "鲸灰流光", description: "鲸灰与流光白", colors: ["#475061", "#f2efe7"] },
  { id: "apricot", name: "梅染乌蓝", description: "梅染与乌蓝", colors: ["#e4a268", "#626a73"] },
  { id: "violet", name: "木紫米白", description: "木紫与米白", colors: ["#4b4e72", "#e9e5d9"] },
] as const;

export type ColorThemeId = (typeof COLOR_THEMES)[number]["id"];
export const COLOR_THEME_STORAGE_KEY = "dhe.color-theme";

const colorTheme = ref<ColorThemeId>("original");
const selectedTheme = readonly(colorTheme);

function isColorTheme(value: unknown): value is ColorThemeId {
  return COLOR_THEMES.some((theme) => theme.id === value);
}

function applyTheme(theme: ColorThemeId): void {
  colorTheme.value = theme;
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-color-theme", theme);
  }
}

/** Call before mounting the app so login and workspace share the same palette. */
export function initializeColorTheme(): void {
  let stored: string | null = null;
  try {
    if (typeof window !== "undefined") stored = window.localStorage.getItem(COLOR_THEME_STORAGE_KEY);
  } catch {
    // Private browsing / blocked storage must not prevent sign-in or rendering.
  }
  applyTheme(isColorTheme(stored) ? stored : "original");
}

function setColorTheme(theme: ColorThemeId): void {
  if (!isColorTheme(theme)) return;
  applyTheme(theme);
  try {
    if (typeof window !== "undefined") window.localStorage.setItem(COLOR_THEME_STORAGE_KEY, theme);
  } catch {
    // Switching still works for this page even when the preference cannot persist.
  }
}

export function useColorTheme() {
  return { colorTheme: selectedTheme, setColorTheme, themes: COLOR_THEMES };
}
