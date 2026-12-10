/** A provisional label while a conversation has no saved title. */
export function dialogueTitle(title: string, displayTitle?: string, firstQuestion?: string): string {
  if (title) return title;
  const question = firstQuestion?.trim().replace(/\s+/gu, " ") || "";
  // A server label can name an attachment that the question only calls “这份文件”.
  if (displayTitle && question && !question.startsWith(displayTitle)) return displayTitle;
  const source = question || displayTitle || "";
  const clause = source.split(/[？?。！!；;\n]/u, 1)[0]?.trim() || source;
  const subject = clause.replace(/^(?:请问[，,、\s]*|(?:请)?帮我\s*)/u, "");
  const definition = /^(?:什么是(.+)|(.+?)(?:是什么|是指什么|指的是什么))$/u.exec(subject);
  const introduction = /^(?:请)?(介绍|解释|总结)(?:一下)?([^，,、]+)$/u.exec(subject);
  let label = subject || clause;
  if (definition) label = (definition[1] || definition[2]).trim() + "说明";
  else if (introduction) label = introduction[2].trim() + introduction[1];
  if (definition || introduction) label = label.replace(/([A-Za-z])(?=[\u4e00-\u9fff])/gu, "$1 ");
  label = label.replace(/[\s，,、：:]+$/u, "");
  const characters = Array.from(label);
  return characters.length > 24 ? characters.slice(0, 23).join("") + "…" : label || "新对话";
}
