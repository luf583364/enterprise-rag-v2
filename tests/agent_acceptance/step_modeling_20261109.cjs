const { chromium } = require('../../apps/web/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const root = path.resolve(__dirname, '../..');
const label = process.argv[2];
if (!['before', 'after'].includes(label)) throw Error('comparison label required');
const output = path.join(root, 'tests/attachment_budget_20261109', label, 'result');
const fixture = path.join(__dirname, 'fixtures/attachment_round_20261109.md');
const prompt = '请总结这份文件，重点对比三类样品的包装、试用条件和交接要求；逐批说明当前待处理事项；说明保修期限和负责人是谁。区分已登记事实、文档建议和无法确认的信息。';
const save = (name, value) => fs.writeFileSync(path.join(output, name + '.json'), JSON.stringify(value, null, 2));

(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  try {
    const context = await browser.newContext();
    const base = 'http://localhost:5149';
    const api = async (method, url, data) => {
      const response = await context.request.fetch(base + url, { method,
        headers: { Origin: 'http://localhost:5173' }, ...data });
      const body = await response.json();
      if (!response.ok()) { save('api-failure', { url, status: response.status(), body }); throw Error(url + ': ' + response.status()); }
      return body;
    };
    await api('POST', '/api/auth/login', {data:{username:process.env.SMOKE_USERNAME,password:process.env.SMOKE_PASSWORD}});
    const availability = await api('GET', '/api/model-access/v1/availability');
    save('availability', availability);
    const session = await api('POST', '/api/sessions', { data: { session_type: 'dialogue',
      title: '附件分析同条件验收', network_preference: { contract_version: 'network-policy.v1',
        answer_method: 'cloud', expected_availability_revision: availability.availability_revision } } });
    save('session', session);
    const bytes = fs.readFileSync(fixture);
    save('sample', { filename: path.basename(fixture), sha256: crypto.createHash('sha256').update(bytes).digest('hex'),
      size: bytes.length, prompt, classification: 'synthetic-only' });
    const original = await api('POST', '/api/chat/attachments/originals', { multipart: {
      session_id: session.session_id, file: { name: path.basename(fixture), mimeType: 'text/markdown', buffer: bytes } } });
    save('original', original);
    let job = await api('POST', `/api/chat/attachments/originals/${original.attachment_ref}/jobs`, { data: {
      schema_version: 'chat-attachment-process.v1', session_id: session.session_id,
      client_correlation_id: crypto.randomUUID(), expected_network_binding_revision: session.network_binding.revision } });
    for (let i = 0; ['queued', 'processing', 'running'].includes(job.status) && i < 90; i++) {
      await new Promise(r => setTimeout(r, 1000));
      job = await api('GET', `/api/chat/attachments/jobs/${job.job_id}?session_id=${session.session_id}`);
    }
    save('job', job);
    if (job.status !== 'ready') throw Error('Attachment not ready: ' + job.status);
    const payload = { message: prompt, session_id: session.session_id, history: [], stream: true,
      client_correlation_id: crypto.randomUUID(), expected_session_revision: session.message_revision,
      workspace_mode: 'auto', delivery_preference: 'answer', network_contract_version: 'network-policy.v1',
      answer_method: 'cloud', expected_network_binding_revision: session.network_binding.revision,
      attachment_refs: [job.attachment_ref], execution_progress_version: 'execution-task-progress.v2',
      delivery_stream_version: 'delivery-stream.v1', verified_section_stream_version: 'verified-section-stream.v1' };
    save('input', payload);
    // Session cookies stay in memory and are sent only to the local application copy.
    const cookies = await context.cookies(base);
    const started = performance.now();
    const response = await fetch(base + '/api/chat', { method: 'POST', headers: {
      'Content-Type': 'application/json', Origin: 'http://localhost:5173',
      Cookie: cookies.map(c => `${c.name}=${c.value}`).join(';') }, body: JSON.stringify(payload) });
    const result = { status: response.status, run_id: response.headers.get('X-Agent-Run-ID'), events: [], timings: [] };
    let pending = '';
    const decoder = new TextDecoder();
    for await (const chunk of response.body) {
      pending += decoder.decode(chunk, { stream: true });
      const lines = pending.split('\n'); pending = lines.pop();
      for (const line of lines) if (line.startsWith('data: ')) {
        result.events.push(JSON.parse(line.slice(6)));
        result.timings.push((performance.now() - started) / 1000);
        save('events', result);
      }
    }
    result.seconds = (performance.now() - started) / 1000;
    pending += decoder.decode();
    if (pending) result.trailing_body = pending;
    save('events', result);
    console.log(JSON.stringify({ label, status: result.status, run_id: result.run_id, seconds: result.seconds,
      types: [...new Set(result.events.map(e => e.type))] }));
  } finally { await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
