import { readonly, ref } from "vue";

export const COLOR_THEMES = [
  { id: "original", category: "classic", name: "原始配色", description: "松绿与暖白", colors: ["#2f6d55", "#f7f5ef"] },
  { id: "slate", category: "classic", name: "鲸灰流光", description: "鲸灰与流光白", colors: ["#475061", "#f2efe7"] },
  { id: "apricot", category: "classic", name: "梅染乌蓝", description: "梅染与乌蓝", colors: ["#e4a268", "#626a73"] },
  { id: "violet", category: "classic", name: "木紫米白", description: "木紫与米白", colors: ["#4b4e72", "#e9e5d9"] },
  { id: "celadon", category: "inspiration", name: "青瓷月桂", description: "青瓷绿 × 月桂米", colors: ["#3fa796", "#e8d9b5"] },
  { id: "dusk", category: "inspiration", name: "暮山晚桃", description: "暮山蓝 × 晚桃粉", colors: ["#4a5f8c", "#e8b4a2"] },
  { id: "garnet", category: "inspiration", name: "石榴奶杏", description: "石榴红 × 奶杏白", colors: ["#b5485d", "#f3e2d1"] },
  { id: "pine", category: "inspiration", name: "松针琥珀", description: "松针绿 × 琥珀金", colors: ["#365b4c", "#d9a441"] },
  { id: "mist", category: "inspiration", name: "雾霭燕麦", description: "雾霭紫 × 燕麦白", colors: ["#8877c7", "#f0e7db"] },
  { id: "rose", category: "inspiration", name: "豆沙墨青", description: "豆沙粉 × 墨青灰", colors: ["#c88697", "#31424d"] },
  { id: "butter", category: "inspiration", name: "酪黄远山", description: "酪黄 × 远山青", colors: ["#e7c86a", "#5d7e7a"] },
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
