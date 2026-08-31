import { describe, expect, it } from "vitest";

import { businessDisplayLabel } from "./businessDisplay";

describe("delivery business display labels", () => {
  it("maps approved LF keys to ordinary business labels", () => {
    expect(businessDisplayLabel("metric.sales_order_count", "fallback")).toBe("销售订单数");
    expect(businessDisplayLabel("dimension.shipment_leave_out_month", "fallback")).toBe("出库月份");
    expect(businessDisplayLabel("analysis.sales_amount_total_by_month", "fallback")).toBe(
      "销售总额月度趋势",
    );
    expect(businessDisplayLabel("metric.period_percent_change", "fallback")).toBe("变化率");
  });

  it("never exposes unknown internal semantic keys", () => {
    expect(businessDisplayLabel("metric.internal_future_value", "fallback")).toBe("受治理指标");
    expect(businessDisplayLabel("analysis.internal_future_view", "fallback")).toBe("月度趋势");
    expect(businessDisplayLabel("普通业务标题", "fallback")).toBe("普通业务标题");
  });
});
