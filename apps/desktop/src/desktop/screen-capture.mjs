import { DEFAULT_WEB_ORIGIN } from "./navigation.mjs";

// A one-shot picker, not a general screen/media permission or filesystem bridge.
export function registerScreenCapture(ipcMain, { getWindow, desktopCapturer, screen, Menu }) {
  let pending = false;
  ipcMain.handle("desktop:capture-screenshot", async event => {
    const window = getWindow();
    const trusted = () => window && !window.isDestroyed() && event.sender === window.webContents
      && event.senderFrame === window.webContents.mainFrame
      && new URL(event.senderFrame.url).origin === DEFAULT_WEB_ORIGIN;
    if (!trusted() || !window.isFocused()) throw new Error("截图仅允许从当前应用窗口发起。");
    if (pending) return null;
    pending = true;
    try {
      const displays = screen.getAllDisplays();
      const options = { types: ["screen", "window"], thumbnailSize: {
        width: Math.max(1920, ...displays.map(display => Math.ceil(display.size.width * display.scaleFactor))),
        height: Math.max(1080, ...displays.map(display => Math.ceil(display.size.height * display.scaleFactor))),
      } };
      const sources = await desktopCapturer.getSources({ ...options, thumbnailSize: { width: 0, height: 0 } });
      if (!trusted() || !sources.length) return null;
      const selectedId = await new Promise(resolve => {
        let selected = null;
        Menu.buildFromTemplate([
          { label: "选择截图的屏幕或窗口", enabled: false },
          { type: "separator" },
          ...sources.map(source => ({ label: source.name, click() { selected = source.id; } })),
        ]).popup({ window, callback() { resolve(selected); } });
      });
      if (!selectedId || !trusted()) return null;
      // Read again after the menu closes so the picker is absent from the image.
      const selected = (await desktopCapturer.getSources(options)).find(source => source.id === selectedId);
      if (!trusted() || !selected || selected.thumbnail.isEmpty()) return null;
      return selected.thumbnail.toPNG();
    } catch {
      throw new Error("无法读取截图，请用系统截图后粘贴。");
    } finally {
      pending = false;
    }
  });
}
