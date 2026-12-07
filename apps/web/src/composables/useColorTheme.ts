import { readonly, ref } from "vue";

export const COLOR_THEMES = [
  { id: "original", category: "classic", name: "原始配色", description: "松绿强调色", colors: ["#2f6d55", "#f7f8fa"] },
  { id: "slate", category: "classic", name: "鲸灰流光", description: "石板灰强调色", colors: ["#3d4860", "#f7f8fa"] },
  { id: "apricot", category: "classic", name: "梅染乌蓝", description: "杏橙强调色", colors: ["#d88742", "#f7f8fa"] },
  { id: "violet", category: "classic", name: "木紫米白", description: "木紫强调色", colors: ["#41476f", "#f7f8fa"] },
  { id: "celadon", category: "inspiration", name: "青瓷月桂", description: "青瓷绿强调色", colors: ["#226a5b", "#f7f8fa"] },
  { id: "dusk", category: "inspiration", name: "暮山晚桃", description: "暮山蓝强调色", colors: ["#405781", "#f7f8fa"] },
  { id: "garnet", category: "inspiration", name: "石榴奶杏", description: "石榴红强调色", colors: ["#933b53", "#f7f8fa"] },
  { id: "pine", category: "inspiration", name: "松针琥珀", description: "松针绿强调色", colors: ["#35614c", "#f7f8fa"] },
  { id: "mist", category: "inspiration", name: "雾霭燕麦", description: "雾霭紫强调色", colors: ["#634d89", "#f7f8fa"] },
  { id: "rose", category: "inspiration", name: "豆沙墨青", description: "豆沙红强调色", colors: ["#894c61", "#f7f8fa"] },
  { id: "butter", category: "inspiration", name: "酪黄远山", description: "酪黄强调色", colors: ["#d7b355", "#f7f8fa"] },
] as const;

export type ColorThemeId = (typeof COLOR_THEMES)[number]["id"];
type WorkspaceBackground = "white" | "gradient";
export const COLOR_THEME_STORAGE_KEY = "dhe.color-theme";
const WORKSPACE_BACKGROUND_STORAGE_KEY = "dhe.workspace-background";

const colorTheme = ref<ColorThemeId>("original");
const selectedTheme = readonly(colorTheme);
const workspaceBackground = ref<WorkspaceBackground>("white");

function isColorTheme(value: unknown): value is ColorThemeId {
  return COLOR_THEMES.some((theme) => theme.id === value);
}

function applyTheme(theme: ColorThemeId): void {
  colorTheme.value = theme;
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-color-theme", theme);
  }
}

function readPreference(key: string): string | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function savePreference(key: string, value: string): void {
  try {
    if (typeof window !== "undefined") window.localStorage.setItem(key, value);
  } catch {
    // Switching still works for this page even when the preference cannot persist.
  }
}

function applyWorkspaceBackground(background: WorkspaceBackground): void {
  workspaceBackground.value = background;
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-workspace-background", background);
  }
}

/** Restore appearance preferences before mounting the app. */
export function initializeColorTheme(): void {
  const storedBackground = readPreference(WORKSPACE_BACKGROUND_STORAGE_KEY);
  applyWorkspaceBackground(storedBackground === "gradient" ? "gradient" : "white");
  const storedTheme = readPreference(COLOR_THEME_STORAGE_KEY);
  applyTheme(isColorTheme(storedTheme) ? storedTheme : "original");
}

function setColorTheme(theme: ColorThemeId): void {
  if (!isColorTheme(theme)) return;
  applyTheme(theme);
  savePreference(COLOR_THEME_STORAGE_KEY, theme);
}

function setWorkspaceBackground(background: WorkspaceBackground): void {
  applyWorkspaceBackground(background);
  savePreference(WORKSPACE_BACKGROUND_STORAGE_KEY, background);
}

export function useColorTheme() {
  return {
    colorTheme: selectedTheme,
    setColorTheme,
    themes: COLOR_THEMES,
    workspaceBackground: readonly(workspaceBackground),
    setWorkspaceBackground,
  };
}
