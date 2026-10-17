/** Capture one user-selected frame; never leave screen sharing running. */
export async function captureScreenshot(signal: AbortSignal): Promise<File> {
  const desktop = typeof window !== "undefined" ? (window as Window & {
    dheScreenCapture?: { capture(): Promise<Uint8Array | null> };
  }).dheScreenCapture : undefined;
  if (desktop) {
    const bytes = await desktop.capture();
    signal.throwIfAborted();
    if (!bytes) throw new DOMException("截图已取消", "AbortError");
    return new File([new Uint8Array(bytes)], `截图-${Date.now()}.png`, { type: "image/png" });
  }
  if (!navigator.mediaDevices?.getDisplayMedia) {
    throw new Error("当前环境不支持直接截图，请用系统截图后在输入框粘贴。");
  }
  const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
  const video = document.createElement("video");
  let timeout: ReturnType<typeof setTimeout> | undefined;
  let abort: (() => void) | undefined;
  try {
    signal.throwIfAborted();
    video.muted = true;
    video.srcObject = stream;
    await Promise.race([
      video.play(),
      new Promise<never>((_, reject) => {
        timeout = setTimeout(() => reject(new Error("截图读取超时，请重新选择窗口。")), 10_000);
        abort = () => reject(new DOMException("截图已取消", "AbortError"));
        signal.addEventListener("abort", abort, { once: true });
      }),
    ]);
    signal.throwIfAborted();
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext("2d");
    if (!context || !canvas.width || !canvas.height) throw new Error("未能读取截图，请重新选择窗口。");
    context.drawImage(video, 0, 0);
    const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
    signal.throwIfAborted();
    if (!blob) throw new Error("截图保存失败，请重试。");
    return new File([blob], `截图-${Date.now()}.png`, { type: "image/png" });
  } finally {
    clearTimeout(timeout);
    if (abort) signal.removeEventListener("abort", abort);
    stream.getTracks().forEach(track => track.stop());
    video.srcObject = null;
  }
}
