"""Three real employee turns against the existing isolated API; no server changes."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys

from openpyxl import load_workbook
import client
from client import ROOT, REPORT, save, session, upload
from dsh_comparison_query import query
import httpx

BASE=ROOT/'tests/dsh_comparison_runtime'
client.BASE=BASE
client.URL='http://127.0.0.1:5128'


def login():
    c=httpx.Client(base_url=client.URL,timeout=360,trust_env=False,
                   headers={'Origin':'http://127.0.0.1:5198'})
    credentials=json.loads((ROOT/'tests/ca27/credentials.json').read_text())
    c.post('/api/auth/login',json=credentials).raise_for_status()
    return c

PREFIX = sys.argv[1] if len(sys.argv)>1 else 'dsh-comparison-agent'
assert PREFIX.startswith('dsh-comparison-') and '/' not in PREFIX and '\\' not in PREFIX
SAMPLE = ROOT/'data/chat_attachments/att_2e727ff7c00a4c568530e3db909f5f66/original.docx'
EXPECTED = 'c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b'
PROMPTS = [
    '请分析文件《视频总结.docx》。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。区分材料原有观点与你提出的补充建议。',
    '把上面的行动建议整理成一个 Excel 行动清单。包含主题、行动建议、具体做法、来源类型四列；来源类型区分“原文明确”和“补充建议”。给我可下载的文件。',
    '只保留表达能力提升相关内容，增加一列“完成标准”，其余列和格式保留，重新导出。',
]


def inspect_result(c, name, wire, current):
    runs = c.get('/api/chat/agent-runs', params={'session_id':current['session_id']})
    save(name+'-runs', {'status':runs.status_code, 'body':runs.json()})
    rows = []
    for statepath in (BASE/'ws/data/bounded-chat-runs').glob('*/state.json'):
        state = json.loads(statepath.read_text(encoding='utf-8'))
        if state.get('correlation_id') != wire['input']['client_correlation_id']:
            continue
        save(name+'-state', state)
        for artifact in state.get('files', []):
            response = c.get(artifact['url'])
            item = {'url':artifact['url'], 'status':response.status_code}
            if response.status_code == 200:
                filename = name+'-'+artifact['artifact_id']+'.xlsx'
                target = REPORT/'evidence'/filename
                target.write_bytes(response.content)
                book = load_workbook(BytesIO(response.content), read_only=True, data_only=False)
                try:
                    item.update(path=str(target), sha256=sha256(response.content).hexdigest(),
                                sheets={s.title:list(s.values) for s in book.worksheets})
                finally:
                    book.close()
            rows.append(item)
    save(name+'-downloads', rows)
    history = c.get('/api/sessions/'+current['session_id']+'/messages')
    save(name+'-history', {'status':history.status_code, 'body':history.json()})


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    assert sha256(SAMPLE.read_bytes()).hexdigest() == EXPECTED
    folder = BASE/'dsh-comparison'
    folder.mkdir(exist_ok=True)
    sample = folder/'视频总结.docx'
    shutil.copyfile(SAMPLE, sample)
    assert sample.read_bytes() == SAMPLE.read_bytes()
    source_manifest = []
    for relative in ['apps/api/app/api/chat.py', 'apps/api/app/application/orchestration/bounded_chat_agent.py',
                     'apps/api/app/application/orchestration/bounded_agent_online.py',
                     'apps/api/app/infrastructure/llm/bounded_agent_model.py']:
        source_manifest.append({'path':relative,
            'root_sha256':sha256((ROOT/relative).read_bytes()).hexdigest(),
            'isolated_sha256':sha256((BASE/'ws'/relative).read_bytes()).hexdigest()})
    save(PREFIX+'-baseline-manifest', {'sample_sha256':EXPECTED, 'sources':source_manifest,
         'limitation':'File digests identify disk source, not already loaded process modules.'})
    with closing(login()) as c:
        current = session(c, 'DSH 文档三轮真实对照 '+PREFIX)
        save(PREFIX+'-session', current)
        ref = upload(c, PREFIX, sample, current)
        if '--grant' in sys.argv:
            from dsh_comparison_permissions import grant_attachment
            grant_attachment(c,ref,PREFIX)
        for index, prompt in enumerate(PROMPTS, 1):
            if '--first-only' in sys.argv and index > 1:
                break
            if '--first-two' in sys.argv and index == 3:
                break
            current = next(s for s in c.get('/api/sessions').json() if s['session_id']==current['session_id'])
            name = PREFIX+'-'+str(index)
            wire = query(c, name, prompt, current, [ref] if index==1 else [])
            inspect_result(c, name, wire, current)
        save(PREFIX+'-session-after', next(s for s in c.get('/api/sessions').json()
                                         if s['session_id']==current['session_id']))
    assert sha256(SAMPLE.read_bytes()).hexdigest() == EXPECTED


if __name__ == '__main__':
    main()
