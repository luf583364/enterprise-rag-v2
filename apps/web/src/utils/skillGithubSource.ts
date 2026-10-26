export interface SkillGithubSource { repository: string; ref: string; directory: string }

/** A slash-containing branch is ambiguous in a tree URL; keep the parsed fields editable. */
export function parseSkillGithubSource(input: string): SkillGithubSource {
  let url: URL;
  try { url = new URL(input.trim()); } catch { throw new Error("请粘贴完整的 GitHub 技能目录链接。"); }
  if (url.protocol !== "https:" || url.hostname !== "github.com" || url.port || url.username || url.password) {
    throw new Error("请使用 https://github.com 的公开技能目录链接。");
  }
  let parts: string[];
  try { parts = url.pathname.replace(/\/$/, "").split("/").slice(1).map(decodeURIComponent); }
  catch { throw new Error("链接编码不正确，请重新复制技能目录链接。"); }
  if (parts.some(part => !part || part === "." || part === ".." || /[\\\x00-\x1f]/.test(part))) {
    throw new Error("技能目录链接包含无效路径。");
  }
  const [owner, repo, type, ref, ...directory] = parts;
  if (!owner || !repo || type !== "tree" || !ref || !directory.length || /\//.test(owner + repo)) {
    throw new Error("请复制具体技能文件夹的链接（包含 /tree/版本/目录），或使用手动填写。");
  }
  return { repository: `${owner}/${repo}`, ref, directory: directory.join("/") };
}
