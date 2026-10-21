import assert from "node:assert/strict";
import test from "node:test";
import { registerScreenCapture } from "../src/desktop/screen-capture.mjs";

function fixture({ cancel = false, changePage = false } = {}) {
  let handle, reads = 0;
  const frame = { url: "http://127.0.0.1:5173/dialogue" };
  const window = { isDestroyed: () => false, isFocused: () => true, webContents: { mainFrame: frame } };
  const source = { id: "screen:1", name: "Screen 1", thumbnail: { isEmpty: () => false, toPNG: () => Buffer.from("png") } };
  registerScreenCapture({ handle(_channel, handler) { handle = handler; } }, {
    getWindow: () => window,
    screen: { getAllDisplays: () => [{ size: { width: 1920, height: 1080 }, scaleFactor: 2 }] },
    desktopCapturer: { async getSources() { reads++; return [source]; } },
    Menu: { buildFromTemplate(template) { return { popup({ callback }) {
      if (!cancel) template.at(-1).click();
      if (changePage) frame.url = "http://external.example/";
      callback();
    } }; } },
  });
  return { invoke: event => handle(event ?? { sender: window.webContents, senderFrame: frame }), window, frame, reads: () => reads };
}
test("capture reads bytes only after explicit source selection and picker dismissal", async () => {
  const f = fixture();
  assert.deepEqual(await f.invoke(), Buffer.from("png"));
  assert.equal(f.reads(), 2);
});
test("cancelled picker does not read image bytes", async () => {
  const f = fixture({ cancel: true });
  assert.equal(await f.invoke(), null);
  assert.equal(f.reads(), 1);
});
test("navigation while choosing a source denies the result", async () => {
  const f = fixture({ changePage: true });
  assert.equal(await f.invoke(), null);
  assert.equal(f.reads(), 1);
});
test("foreign windows, iframes and the launcher cannot use capture", async () => {
  const f = fixture();
  await assert.rejects(f.invoke({ sender: {}, senderFrame: f.frame }));
  await assert.rejects(f.invoke({ sender: f.window.webContents, senderFrame: { ...f.frame } }));
  f.frame.url = "file:///launcher.html";
  await assert.rejects(f.invoke());
  assert.equal(f.reads(), 0);
});
