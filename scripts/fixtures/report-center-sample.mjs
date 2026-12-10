// Synthetic records shared by browser acceptance and the public offline build.
const groups = [
  ['销售经营月报', 'sales_standard_v1', '2026 年 9 月', 'complete', false, []],
  ['物流经营周报', 'logistics_standard_v1', '2026-10-12 — 2026-10-18', 'limited', false, ['部分运输记录缺少签收时间，相关时效指标不完整。']],
  ['历史销售月报', 'fixed_sales_monthly', '2025-06-01 — 2025-06-30', 'unknown', true, []],
  ['analysis_result报告', 'analysis_result', '2020-01-01 — 2020-12-31', 'unknown', true, []],
  ['客户结构专题分析', 'ad_hoc', '2026 年第三季度', 'complete', false, []],
].map(([title, family, period, quality, legacy, limitations], index) => {
  const latest = { report_id: `report-${index}`, revision: 2, schema_version: 'report-snapshot.v4', definition_id: `definition-${index}`,
    report_family: family, report_profile_id: `profile-${index}`, report_profile_revision: 1, title, granularity: index === 1 ? 'week' : 'month',
    period_mode: 'completed', period_label: period, period_start: '2026-09-01', period_end_exclusive: '2026-10-01', quality,
    limitation_codes: [], material_limitations: limitations, data_as_of: '2026-10-20T08:42:00Z', created_at: '2026-10-20T08:45:00Z',
    created_by: 'report-review', status: 'generated', is_latest: true, is_archived: false, legacy_read_only: legacy,
    available_formats: ['html', 'pdf', 'xlsx', 'csv'] };
  return { group_key: `group-${index}`, ...latest, latest, versions: [latest, { ...latest, revision: 1, is_latest: false, created_at: '2026-10-19T08:45:00Z' }] };
});
const jobs = Array.from({ length: 11 }, (_, i) => ({ artifact_id: `export-${i}`, report_id: `report-${i % 5}`, report_revision: 2,
  report_title: i === 10 ? '2020年第1季度销售额季报' : `${groups[i % 5].period_label}${groups[i % 5].title}`,
  format: ['pdf', 'xlsx', 'html', 'csv'][i % 4], status: ['ready', 'running', 'queued', 'failed', 'denied'][i % 5],
  created_at: '2026-10-22T04:36:00Z', created_by: 'report-review', file_size_bytes: 1024,
  error_message: i % 5 === 3 ? '文件生成失败，请重新导出。' : i % 5 === 4 ? '当前资源授权已失效。' : null }));
const analyses = [{ analysis_output_ref: { artifact_id: 'analysis-review', artifact_schema_version: 'analysis-output-envelope.v2', revision: 1, artifact_hash: 'a'.repeat(64) }, metric_ids: ['销售收入'], dimension_ids: [], outcome: 'deliverable', limitation_codes: [], data_as_of: '2026-10-20T00:00:00Z', produced_at: '2026-10-21T00:00:00Z' }];
export { groups, jobs, analyses };
