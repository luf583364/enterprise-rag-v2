/** Offline candidate observations, not verified business customers or trade volume. */
export interface TradeMonth { month: string; records: number }
export interface TradeEvidence {
  record_id: string; source_index: number; date: string | null; supplier: string;
  product: string; description: string; hs_code: string; bill: string;
}
export interface TradeBuyer {
  key: string; name: string; identity_basis: "id" | "name"; logistics_hint: boolean;
  records: number; first_date: string | null; last_date: string | null;
  active_months: number; months: TradeMonth[]; supplier_count: number; evidence: TradeEvidence[];
}
export interface TradeCohort {
  id: "raw_material_candidate" | "finished_product_candidate" | "review_required" | "outside_pp_default";
  label: string; records: number; missing_date: number; missing_buyer: number;
  buyer_count: number; repeat_buyers: number; displayed_buyers: number; buyers: TradeBuyer[];
  months: TradeMonth[]; countries: { country: string; records: number }[];
}
export interface ForeignTradeSnapshot {
  schema_version: "foreign-trade-snapshot.v1"; source_id: "foreign_trade_local";
  source_file: "soho_pp_all_records.json"; source_sha256: string; rule_hash: string;
  snapshot_id: string; generated_at: string; records: number;
  period_start: string | null; period_end: string | null; cohorts: TradeCohort[]; limitations: string[];
}
export interface ForeignTradeResponse {
  request_id: string; trace_id: string; snapshot: ForeignTradeSnapshot;
}
