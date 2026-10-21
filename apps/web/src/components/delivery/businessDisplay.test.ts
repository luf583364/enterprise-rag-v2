import { describe, expect, it } from "vitest";

import { businessDisplayLabel, businessDisplayValue } from "./businessDisplay";

describe("delivery business display labels", () => {
  it("formats approved CNY strings without losing precision or inventing a currency", () => {
    expect(businessDisplayValue("9007199254740993.0100 CNY", "sales_amount_total"))
      .toBe("9,007,199,254,740,993.0100 元");
    expect(businessDisplayValue("-1234.50 CNY", "sales_amount_total")).toBe("-1,234.50 元");
    expect(businessDisplayValue("1234.50", "sales_amount_total")).toBe("1234.50");
  });
  it("localizes only known logistics units without converting decimal strings", () => {
    expect(businessDisplayValue("9007199254740993.0100 tonne", "delivery_quantity_total")).toBe("9007199254740993.0100 吨");
    expect(businessDisplayValue("65,522 count", "shipment_count")).toBe("65,522 票");
    expect(businessDisplayValue("42 count", "sales_order_count")).toBe("42 count");
    expect(businessDisplayValue("说明 count", "shipment_count")).toBe("说明 count");
    expect(businessDisplayValue("—", "shipment_count")).toBe("—");
    expect(businessDisplayValue("0 count", "shipment_count")).toBe("0 票");
  });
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
