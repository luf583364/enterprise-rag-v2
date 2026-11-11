import { describe, expect, it } from "vitest";
import { parseSkillGithubSource } from "./skillGithubSource";

describe("GitHub skill source", () => {
  it("extracts a skill directory and preserves an explicit version", () => {
    expect(parseSkillGithubSource(" https://github.com/org/repo/tree/v1.2/skills/table/ ")).toEqual({ repository: "org/repo", ref: "v1.2", directory: "skills/table" });
    expect(parseSkillGithubSource("https://github.com/org/repo/tree/feature%2Ftable/skills/table").ref).toBe("feature/table");
  });
  it.each(["https://evil.test/org/repo/tree/main/skill", "http://github.com/org/repo/tree/main/skill", "https://github.com@evil.test/org/repo/tree/main/skill", "https://token@github.com/org/repo/tree/main/skill", "https://github.com/org/repo", "https://github.com/org/repo/blob/main/SKILL.md", "https://github.com/org/repo/tree/main/%ZZ", "https://github.com/org/repo/tree/main/%5Csecret"])("rejects invalid or ambiguous input %s", input => {
    expect(() => parseSkillGithubSource(input)).toThrow();
  });
});
