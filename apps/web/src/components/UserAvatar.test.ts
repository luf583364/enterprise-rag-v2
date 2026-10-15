import { describe, expect, it } from "vitest";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import UserAvatar from "./UserAvatar.vue";

describe("UserAvatar", () => {
  it.each([
    ["Shuker", "admin", "S"],
    ["admin", "other", "A"],
    ["张三", "zhang", "张"],
    ["李明", "li", "李"],
    ["  ", "shuker", "S"],
    ["", "admin", "A"],
    ["", "", "用"],
    ["person@example.com", "admin", "A"],
    ["person@example.com", "person@example.com", "用"],
    ["🤖", "", "用"],
  ])("uses a safe initial for %s / %s", async (display_name, username, expected) => {
    const html = await renderToString(h(UserAvatar, { user: { display_name, username } }));
    expect(html).toContain(`>${expected}</span>`);
    expect(html).not.toContain("person@example.com");
    expect(html).not.toContain("🤖");
  });

  it("handles unavailable identity and configurable size", async () => {
    const html = await renderToString(h(UserAvatar, { size: 32 }));
    expect(html).toContain('width:32px;height:32px;');
    expect(html).toContain(">用</span>");
  });
});
