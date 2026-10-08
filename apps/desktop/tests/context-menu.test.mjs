import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import { attachTextContextMenu, textContextMenu } from "../src/desktop/context-menu.mjs";

test("empty input allows paste without enabling copy or undo", () => {
  const items = textContextMenu({ isEditable: true, editFlags: { canPaste: true } });
  assert.deepEqual(items.filter((item) => item.enabled).map((item) => item.role), ["paste"]);
  assert.deepEqual(items.filter((item) => item.role).map((item) => item.role),
    ["undo", "redo", "cut", "copy", "paste", "selectAll"]);
});

test("selected editable text respects Chromium action availability", () => {
  const items = textContextMenu({
    isEditable: true,
    selectionText: "待发送内容",
    editFlags: { canUndo: true, canCut: true, canCopy: true, canSelectAll: true },
  });
  assert.deepEqual(items.filter((item) => item.enabled).map((item) => item.role),
    ["undo", "cut", "copy", "selectAll"]);
});

test("read-only answers offer copy only; blank page has no menu", () => {
  assert.deepEqual(textContextMenu({
    isEditable: false, selectionText: "回答", editFlags: { canCopy: true },
  }), [{ role: "copy", label: "复制", enabled: true }]);
  assert.deepEqual(textContextMenu({ isEditable: false, selectionText: "" }), []);
});

test("native context-menu event opens the menu on its owning window", () => {
  const window = { webContents: new EventEmitter() };
  const opened = [];
  attachTextContextMenu(window, {
    buildFromTemplate(template) {
      return { popup(options) { opened.push({ template, options }); } };
    },
  });
  window.webContents.emit("context-menu", {}, { isEditable: true, editFlags: { canPaste: true } });
  assert.equal(opened.length, 1);
  assert.equal(opened[0].options.window, window);
  assert.equal(opened[0].template.find((item) => item.role === "paste").enabled, true);
  window.webContents.emit("context-menu", {}, { isEditable: false, selectionText: "" });
  assert.equal(opened.length, 1);
});
