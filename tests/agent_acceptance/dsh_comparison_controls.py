"""Real-model controls independent of the recommendation Analysis repair."""
from contextlib import closing
from hashlib import sha256
import json
import sys
from docx import Document
from dsh_comparison_baseline import BASE,ROOT,login,inspect_result
from dsh_comparison_permissions import grant_attachment
from client import session,upload,query,save,REPORT


PREFIX=sys.argv[1] if len(sys.argv)>1 else "dsh-comparison-controls"
assert PREFIX.startswith("dsh-comparison-") and "/" not in PREFIX and "\\" not in PREFIX

def run():
    folder=BASE/'dsh-comparison';folder.mkdir(exist_ok=True)
    sample=folder/'交接记录样本.docx'
    doc=Document();doc.add_heading('三项交接记录',0)
    original=['复核序号，负责人甲组，截止日期2026年11月4日。',
              '清点资料，负责人乙组，截止日期2026年11月6日。',
              '更新手册，负责人和截止日期尚未指定。']
    for line in original:doc.add_paragraph(line)
    doc.save(sample)
    save(PREFIX+'-source',{'paragraphs':original,'sha256':sha256(sample.read_bytes()).hexdigest(),
        'expected_rows':[['复核序号','甲组','2026年11月4日'],['清点资料','乙组','2026年11月6日'],['更新手册','待确认','待确认']],
        'scope_note':'首次变体要求留空未符合；本次按既有ExtractedTable合同明确要求待确认，旧失败证据保留。'})
    with closing(login()) as c:
        s=session(c,'DSH control verbatim variant');ref=upload(c,PREFIX+'-variant',sample,s)
        grant_attachment(c,ref,PREFIX+'-variant')
        message='读取这份交接记录，把任务、负责人、截止日期三列逐字摘录为Excel。缺失字段标为待确认，不做分析，不补充建议，不改写原文日期。给我下载文件。'
        w=query(c,PREFIX+'-variant',message,s,[ref]);inspect_result(c,PREFIX+'-variant',w,s)
        downloads=json.loads((REPORT/'evidence'/(PREFIX+'-variant-downloads.json')).read_text(encoding='utf-8'))
        expected=[['任务','负责人','截止日期'],['复核序号','甲组','2026年11月4日'],
                  ['清点资料','乙组','2026年11月6日'],['更新手册','待确认','待确认']]
        data_sheets=[rows for d in downloads for title,rows in d.get('sheets',{}).items() if title!='来源明细']
        save(PREFIX+'-variant-content-check',{'expected':expected,'actual':data_sheets,'match':data_sheets==[expected]})
        state_path=next(p for p in (BASE/'ws/data/bounded-chat-runs').glob('*/state.json')
                        if json.loads(p.read_text(encoding='utf-8'))['correlation_id']==w['input']['client_correlation_id'])
        before=json.loads(state_path.read_text(encoding='utf-8'))
        timestamps={p.name:p.stat().st_mtime_ns for p in state_path.parent.glob('*.xlsx')}
        replay=c.post('/api/chat',json=w['input']);replay.raise_for_status()
        after=json.loads(state_path.read_text(encoding='utf-8'))
        checks={'same_run':replay.headers.get('x-agent-run-id')==before['run_id'],
                'no_new_model':before['model_calls']==after['model_calls'],
                'no_new_tools':before['tool_calls']==after['tool_calls'],
                'same_files':before['files']==after['files'],
                'same_file_mtimes':timestamps=={p.name:p.stat().st_mtime_ns for p in state_path.parent.glob('*.xlsx')},
                'changed_input_same_key_rejected':c.post('/api/chat',json=w['input']|{'message':message+'增加备注列。'}).status_code==409}
        save(PREFIX+'-idempotency',checks)
        assert all(checks.values()),checks
        fresh=next(x for x in c.get('/api/sessions').json() if x['session_id']==s['session_id'])
        w=query(c,PREFIX+'-no-execute',
            '先不要读取文件，不生成文件，也不要查询数据；只解释接下来怎样核对表格内容，简短说明即可。',fresh)
        inspect_result(c,PREFIX+'-no-execute',w,fresh)
        correction=session(c,'DSH control real tool correction')
        w=query(c,PREFIX+'-correction',
            '请生成一个Excel，工作表名称使用“待办/清单”。内容只有一行：甲组负责复核序号。只使用本条原文，任务、负责人两列，不要读取附件。',correction)
        inspect_result(c,PREFIX+'-correction',w,correction)
        current=next(x for x in c.get('/api/sessions').json() if x['session_id']==correction['session_id'])
        w=query(c,PREFIX+'-new-version',
            '重新生成Excel，工作表名称改为“任务清单新版”；内容只有一行：乙组负责清点资料。任务、负责人两列。以本条原文为准，不读取附件。',current)
        inspect_result(c,PREFIX+'-new-version',w,current)


if __name__=='__main__':run()
