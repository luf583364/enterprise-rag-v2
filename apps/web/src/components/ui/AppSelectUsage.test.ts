import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const sourceRoot = fileURLToPath(new URL("../../", import.meta.url));

function vueFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return vueFiles(path);
    return entry.isFile() && entry.name.endsWith(".vue") ? [path] : [];
  });
}

describe("shared dropdown adoption", () => {
  it("keeps native select elements out of application templates", () => {
    const offenders = vueFiles(sourceRoot)
      .filter((path) => readFileSync(path, "utf8").includes("<select"))
      .map((path) => path.slice(sourceRoot.length));

    expect(offenders).toEqual([]);
  });
});
