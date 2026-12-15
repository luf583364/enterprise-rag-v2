// Synthetic records shared by browser acceptance and the public offline build.
const keys = ['knowledge', 'sales', 'logistics', 'foreign_trade'];
const names = ['企业知识库', '销售数据库', '物流数据库', '外贸离线快照'];
const kinds = ['kb_release', 'query_rule', 'query_rule', 'foreign_trade_snapshot'];
const verify = { status: 'not_verified', checked_at: null, basis_ref: null };
const section = items => ({ status: items.length ? 'ready' : 'empty', observed_at: '2026-10-21T00:00:00Z', reason_code: null, items });
const refs = keys.map((key, index) => ({ kind: kinds[index], id: `fixture.${key}`, version: 'fixture-v1', definition_hash: null }));
const fixture = {
  schema_version: 'data-service-hub.catalog.v0.1', request_id: 'offline-browser-fixture', generated_at: '2026-10-21T00:00:00Z', consistency: 'per_authority',
  resources: section(keys.map((key, index) => ({ resource_key: key, display_name: names[index],
    mode: index === 0 ? 'knowledge_release' : index === 3 ? 'offline_snapshot' : 'read_only_database', source_ids: [`fixture-source-${index}`],
    configuration: index === 2 ? 'unknown' : 'ready', publication: 'published', authority_refs: [refs[index]], data_as_of: null,
    verification: verify, limitations: ['测试夹具；不证明真实业务源已接通。'] }))),
  services: section(keys.map((key, index) => ({ resource_key: key, display_name: `测试：${names[index]}服务`,
    kind: index === 0 ? 'knowledge_retrieval' : index === 3 ? 'snapshot_read' : 'controlled_query', authority_ref: refs[index],
    source_id: `fixture-source-${index}`, source_version: 'fixture-source-v1', data_as_of: null, enabled: index === 1 ? false : null,
    ready: index === 1 ? false : null, source_ready: index === 1 ? true : null, revision: index === 1 ? 2 : null,
    metric_id: index === 1 ? 'fixture.existing_metric' : null, input_summary: ['原合同输入摘要'], output_summary: ['原合同输出摘要'],
    verification: verify, limitations: ['测试夹具；不代表可执行授权。'] }))),
  mappings: section([{ resource_key: 'sales', source_id: 'fixture-source-1', reviewed_binding_count: 2,
    registry_release_ref: { kind: 'entity_registry_release', id: 'fixture.active-registry', version: 'fixture-v1', definition_hash: 'b'.repeat(64) },
    metric_ids: ['fixture.existing_metric'] }]),
};
export { fixture };
