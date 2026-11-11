import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import ProfileTagEditor from "./ProfileTagEditor.vue";
import source from "./ProfileTagEditor.vue?raw";
import { mergeProfileTerms, normalizedProfileTerms, removeProfileTerm } from "@/utils/profileTerms";

describe("ProfileTagEditor", () => {
  it("splits pasted or typed profile terms and removes duplicates", () => {
    expect(mergeProfileTerms(["员工考勤"], "请假，出差, 员工考勤\n对外接待", 64)).toEqual([
      "员工考勤",
      "请假",
      "出差",
      "对外接待",
    ]);
    expect(normalizedProfileTerms(["出差", "员工考勤", "出差", " 请假 "])).toEqual([
      "出差",
      "员工考勤",
      "请假",
    ]);
  });

  it("exposes removable tags, a truthful count, and keyboard removal", async () => {
    const html = await renderToString(
      h(ProfileTagEditor, {
        modelValue: ["考勤与工时管理", "休假与请假管理"],
        label: "业务领域",
        placeholder: "输入业务领域",
        maxItems: 32,
      }),
    );

    expect(html).toContain("已添加 2 / 32");
    expect(html).toContain('aria-label="移除考勤与工时管理"');
    expect(removeProfileTerm(["考勤与工时管理", "休假与请假管理"], "考勤与工时管理")).toEqual([
      "休假与请假管理",
    ]);
    expect(source).toContain('event.key === "Backspace"');
    expect(source).toContain("props.modelValue.slice(0, -1)");
  });

  it("keeps IME input safe and uses an accessible field contract", () => {
    expect(source).toContain("compositionstart");
    expect(source).toContain("compositionend");
    expect(source).toContain("<fieldset");
    expect(source).toContain('aria-live="polite"');
    expect(source).toContain('class="profile-tag-list field-shell"');
  });
});
