const $ = id => document.getElementById(id);
const report = $('report'), prompt = $('prompt'), send = $('send');
const scrollArea = $('conversation-scroll');
let busy = false, stream = null, lastSourceButton = null, toastTimer;
let followLatest = true, readerPaused = false, startedAt = 0;

function notify(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').hidden = true, 3000);
}
function updateInput() {
  prompt.style.height = 'auto';
  prompt.style.height = Math.min(prompt.scrollHeight, 120) + 'px';
  send.disabled = busy || !prompt.value.trim();
}
function setExpanded(open) {
  $('task-toggle').setAttribute('aria-expanded', String(open));
  $('task-steps').hidden = !open;
}
function closeEvidence() {
  const wasOpen = !$('evidence-panel').hidden;
  $('evidence-panel').hidden = true;
  $('workspace').classList.remove('sources-open');
  document.querySelector('.source-trigger')?.setAttribute('aria-expanded', 'false');
  if (wasOpen && lastSourceButton?.isConnected) lastSourceButton.focus();
}
function openEvidence(button) {
  lastSourceButton = button;
  $('evidence-panel').hidden = false;
  $('workspace').classList.add('sources-open');
  document.querySelector('.source-trigger')?.setAttribute('aria-expanded', 'true');
  document.querySelectorAll('.source-entry').forEach(entry => {
    entry.classList.toggle('active', entry.id === 'source-' + button.dataset.source);
  });
  $('evidence-panel').focus({ preventScroll: true });
  if (button.dataset.source !== 'all') {
    $('source-' + button.dataset.source)?.scrollIntoView({ block: 'nearest' });
  }
}
function updateLatestButton() {
  $('latest').hidden = !busy || followLatest;
}
function followOutput() {
  if (followLatest && !window.getSelection()?.toString()) {
    scrollArea.scrollTo({ top: scrollArea.scrollHeight, behavior: 'instant' });
  }
}
function setBusy(value) {
  busy = value;
  report.setAttribute('aria-busy', String(value));
  $('task-toggle').dataset.busy = String(value);
  $('task-toggle').querySelector('.status-icon use').setAttribute('href', value ? '#i-refresh' : '#i-check');
  $('stop-output').hidden = !value;
  $('replay').disabled = value;
  updateInput();
  updateLatestButton();
}
function endStream(message, error = false) {
  stream?.close();
  stream = null;
  setBusy(false);
  $('loading').hidden = true;
  report.querySelectorAll('.is-writing').forEach(el => el.classList.remove('is-writing'));
  document.querySelectorAll('.step').forEach(el => el.classList.remove('active'));
  $('task-label').textContent = message;
  if (message !== '分析已完成') $('task-toggle').querySelector('.status-icon use').setAttribute('href', error ? '#i-close' : '#i-stop');
  $('task-meta').textContent = error ? '· 已保留收到的示例内容' : '· 示例报告 · 3 项来源';
  report.querySelectorAll('[data-pending-total]').forEach(block => {
    block.setAttribute('aria-busy', 'false');
    if (+block.dataset.received < +block.dataset.pendingTotal) {
      const status = block.querySelector('[data-stream-status]');
      if (status) {
        status.textContent = `接收已停止 ${block.dataset.received}/${block.dataset.pendingTotal}`;
        status.classList.add('data-interrupted');
      }
    }
  });
}
function stopOutput() {
  if (!busy) return;
  const hasPartial = report.children.length > 0;
  endStream('输出已停止');
  $('task-meta').textContent = hasPartial ? '· 已保留部分内容，报告尚未完成' : '· 尚未开始输出报告';
  $('cancelled').hidden = false;
  $('cancelled').firstChild.textContent = hasPartial ? '已停止输出，下面保留已收到的部分报告。' : '已停止本次预览。';
  report.hidden = !hasPartial;
}
function startDemo() {
  stream?.close();
  closeEvidence();
  startedAt = performance.now();
  followLatest = true;
  readerPaused = false;
  report.replaceChildren();
  report.hidden = true;
  $('cancelled').hidden = true;
  $('loading').hidden = false;
  $('task-label').textContent = '正在准备示例分析';
  $('task-meta').textContent = '· 演示执行';
  setExpanded(false);
  scrollArea.scrollTop = 0;
  setBusy(true);
  const current = new EventSource('/api/preview/stream');
  stream = current;
  const listen = (type, handler) => current.addEventListener(type, event => {
    if (stream !== current) return;
    try { handler(JSON.parse(event.data)); }
    catch { failStream('输出格式异常，已保留收到的内容。'); }
  });
  listen('step', data => {
    $('task-label').textContent = data.label;
    $('task-meta').textContent = `· 演示执行 · 第 ${data.index + 1} / 4 步`;
    document.querySelectorAll('.step').forEach((el, n) => el.classList.toggle('active', n === data.index));
  });
  listen('block', data => {
    if (!/^[a-z-]+$/.test(data.id) || typeof data.html !== 'string') throw new Error('Invalid block');
    $('loading').hidden = true;
    report.hidden = false;
    $('task-label').textContent = '正在输出分析报告';
    $('task-meta').textContent = '· 流式预览 · 可随时停止';
    const block = document.createElement('div');
    block.id = 'stream-' + data.id;
    block.className = 'stream-block';
    // The endpoint only returns this preview's authored HTML, never user or model HTML.
    block.innerHTML = data.html;
    if (data.pending_items !== undefined) {
      if (!Number.isInteger(data.pending_items) || data.pending_items < 1) throw new Error('Invalid data count');
      block.dataset.pendingTotal = data.pending_items;
      block.dataset.received = '0';
      block.setAttribute('aria-busy', 'true');
      block.querySelector('[data-stream-status]')?.setAttribute('role', 'status');
    }
    if (data.writing) block.firstElementChild?.classList.add('is-writing');
    report.append(block);
    followOutput();
  });
  listen('data_item', data => {
    if (!/^[a-z-]+$/.test(data.id) || !/^[a-z-]+$/.test(data.key) || typeof data.html !== 'string') throw new Error('Invalid data item');
    const block = $('stream-' + data.id);
    if (!block || data.total !== +block.dataset.pendingTotal || data.completed !== +block.dataset.received + 1) throw new Error('Out-of-order data item');
    const target = block.querySelector(`[data-stream-item="${data.key}"]`);
    if (!target || !target.classList.contains('data-pending')) throw new Error('Missing or duplicate data item');
    let incoming;
    if (target.namespaceURI === 'http://www.w3.org/2000/svg') {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.innerHTML = data.html;
      incoming = svg.firstElementChild;
    } else {
      const template = document.createElement('template');
      template.innerHTML = data.html;
      incoming = template.content.firstElementChild;
    }
    if (!incoming || incoming.tagName !== target.tagName || incoming.dataset.streamItem !== data.key) throw new Error('Data item identity mismatch');
    incoming.classList.add('data-arrived');
    target.replaceWith(incoming);
    block.dataset.received = data.completed;
    const status = block.querySelector('[data-stream-status]');
    if (status) status.textContent = data.completed === data.total ? `数据已完整 ${data.completed}/${data.total}` : `正在接收 ${data.completed}/${data.total}`;
    followOutput();
  });
  listen('delta', data => {
    if (!/^[a-z-]+$/.test(data.id) || !Number.isInteger(data.node) || typeof data.text !== 'string') throw new Error('Invalid delta');
    const node = $('stream-' + data.id)?.querySelector(`[data-stream-node="${data.node}"]`);
    if (!node) throw new Error('Missing text node');
    node.append(document.createTextNode(data.text));
    followOutput();
  });
  listen('block_end', data => {
    const block = $('stream-' + data.id);
    if (block?.dataset.pendingTotal && +block.dataset.received !== +block.dataset.pendingTotal) throw new Error('Incomplete data block');
    block?.setAttribute('aria-busy', 'false');
    block?.querySelector('.is-writing')?.classList.remove('is-writing');
  });
  listen('done', data => {
    if (report.children.length !== data.blocks || [...report.querySelectorAll('[data-pending-total]')].some(block => +block.dataset.received !== +block.dataset.pendingTotal)) throw new Error('Incomplete report');
    endStream('分析已完成');
    $('task-meta').textContent = `· 示例报告 · 3 项来源 · ${((performance.now() - startedAt) / 1000).toFixed(1)} 秒`;
  });
  current.onerror = () => {
    if (stream === current) failStream('连接已中断，已保留收到的内容。');
  };
}
function failStream(message) {
  endStream('输出未完成', true);
  $('cancelled').hidden = false;
  $('cancelled').firstChild.textContent = message;
  report.hidden = report.children.length === 0;
}

prompt.addEventListener('input', updateInput);
prompt.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!send.disabled) $('composer').requestSubmit();
  }
});
$('task-toggle').addEventListener('click', () => setExpanded($('task-steps').hidden));
$('close-evidence').addEventListener('click', closeEvidence);
$('replay').addEventListener('click', startDemo);
$('retry').addEventListener('click', startDemo);
$('cancel').addEventListener('click', stopOutput);
$('stop-output').addEventListener('click', stopOutput);
scrollArea.addEventListener('scroll', () => {
  const atBottom = scrollArea.scrollHeight - scrollArea.scrollTop - scrollArea.clientHeight < 8;
  if (!readerPaused || atBottom && scrollArea.scrollTop > 0) {
    followLatest = atBottom;
    if (atBottom) readerPaused = false;
  }
  updateLatestButton();
});
scrollArea.addEventListener('wheel', event => {
  if (busy && event.deltaY < 0) { readerPaused = true; followLatest = false; updateLatestButton(); }
}, { passive: true });
document.addEventListener('selectionchange', () => {
  if (busy && window.getSelection()?.toString()) { readerPaused = true; followLatest = false; updateLatestButton(); }
});
$('latest').addEventListener('click', () => { readerPaused = false; followLatest = true; followOutput(); updateLatestButton(); });
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    closeEvidence();
    $('sidebar').classList.remove('mobile-open');
    $('mobile-menu').setAttribute('aria-expanded', 'false');
  }
});
document.addEventListener('click', async event => {
  const source = event.target.closest('[data-source]');
  if (source) openEvidence(source);
  const followup = event.target.closest('[data-followup]');
  if (followup) { prompt.value = followup.dataset.followup; updateInput(); prompt.focus(); }
  if (event.target.closest('#copy-report')) {
    try { await navigator.clipboard.writeText(report.innerText); notify('已复制示例报告'); }
    catch { notify('复制未完成，请选中报告文字复制'); }
  }
  if (event.target.closest('#download-report')) {
    const blob = new Blob(['界面预览 · 以下全部为示例数据\n\n' + report.innerText], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = 'PP销售分析_界面示例.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    notify('已下载示例报告文本');
  }
});
$('composer').addEventListener('submit', event => {
  event.preventDefault();
  if (!prompt.value.trim() || busy) return;
  $('question').textContent = prompt.value.trim();
  prompt.value = '';
  updateInput();
  startDemo();
  notify('以示例报告演示流式输出，未调用业务模型');
});
$('new-chat').addEventListener('click', () => { prompt.value = ''; updateInput(); prompt.focus(); notify('输入一个问题，预览提问与执行过程'); });
document.querySelectorAll('[data-history]').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('[data-history]').forEach(el => el.classList.toggle('selected', el === button));
  prompt.value = button.dataset.history;
  updateInput();
  prompt.focus();
  notify('已放入输入框；历史内容为演示入口');
}));
$('method').addEventListener('click', () => {
  $('method-info').hidden = !$('method-info').hidden;
  $('method').setAttribute('aria-expanded', String(!$('method-info').hidden));
});
$('attach').addEventListener('click', () => $('file-input').click());
$('file-input').addEventListener('change', () => {
  const file = $('file-input').files[0];
  if (file) {
    $('attachment-name').textContent = '参考文件：' + file.name + '（仅选择，不上传）';
    $('attachment-name').hidden = false;
    notify('文件仅在本地选择，未上传');
  }
});
$('collapse-nav').addEventListener('click', () => $('app').classList.add('nav-collapsed'));
$('mobile-menu').addEventListener('click', () => {
  if (innerWidth > 650) {
    $('app').classList.remove('nav-collapsed');
    $('mobile-menu').setAttribute('aria-expanded', 'true');
  } else {
    $('sidebar').classList.toggle('mobile-open');
    $('mobile-menu').setAttribute('aria-expanded', String($('sidebar').classList.contains('mobile-open')));
  }
});
if (new URLSearchParams(location.search).has('play')) startDemo();
window.addEventListener('pagehide', () => stream?.close());
