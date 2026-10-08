export function textContextMenu({ isEditable, selectionText, editFlags = {} }) {
  const item = (role, label, flag) => ({ role, label, enabled: Boolean(editFlags[flag]) });
  if (isEditable) {
    return [
      item("undo", "撤销", "canUndo"),
      item("redo", "重做", "canRedo"),
      { type: "separator" },
      item("cut", "剪切", "canCut"),
      item("copy", "复制", "canCopy"),
      item("paste", "粘贴", "canPaste"),
      { type: "separator" },
      item("selectAll", "全选", "canSelectAll"),
    ];
  }
  return selectionText ? [item("copy", "复制", "canCopy")] : [];
}

export function attachTextContextMenu(window, Menu) {
  window.webContents.on("context-menu", (_event, params) => {
    const template = textContextMenu(params);
    if (template.length) Menu.buildFromTemplate(template).popup({ window });
  });
}
