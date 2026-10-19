import { describe, expect, it } from "vitest";
import { compactDecimal } from "./decimalDisplay";

describe("BI decimal presentation", () => {
  it("scales exact decimal strings without Number precision loss", () => {
    expect(compactDecimal("14204779443.75")).toEqual({ value: "142.05", scale: "亿" });
    expect(compactDecimal("9007199254740993.0100")).toEqual({ value: "90071992.55", scale: "亿" });
    expect(compactDecimal("-12500.5000")).toEqual({ value: "-1.25", scale: "万" });
    expect(compactDecimal("9999.0100")).toEqual({ value: "9,999.0100", scale: "" });
    expect(compactDecimal(null).value).toBe("—");
  });
});
