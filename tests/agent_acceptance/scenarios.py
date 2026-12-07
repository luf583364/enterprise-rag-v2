"""Small authored fixtures and independent expectations for real chat acceptance."""
import json
from contextlib import closing
from pathlib import Path
from client import BASE, REPORT, login, query, session, upload, save

def fixtures():
    from docx import Document
    from openpyxl import Workbook
    folder=BASE/'fixtures';folder.mkdir(exist_ok=True)
    text=['项目例会记录','张敏负责核对采购清单，截止日期2026年11月5日。',
          '王磊负责准备培训材料，完成日期待定。','更新值班表，负责人和截止日期尚未指定。']
    document=Document()
    for line in text:document.add_paragraph(line)
    document.save(folder/'meeting.docx')
    rows=[['客户','2024订单数','2025订单数'],['甲',10,14],['乙',20,22]]
    book=Workbook();sheet=book.active
    for row in rows:sheet.append(row)
    book.save(folder/'counts.xlsx');book.close()
    (folder/'counts.csv').write_text('\n'.join(','.join(map(str,r)) for r in rows),encoding='utf-8-sig')
    (folder/'empty.csv').write_bytes(b'')
    (folder/'missing-header.csv').write_text(',负责人\n核对清单,张敏\n准备材料,\n',encoding='utf-8-sig')
    (folder/'unsupported.exe').write_bytes(b'not an executable')
    (folder/'broken.docx').write_bytes(b'not a zip document')
    save('fixture-expectations',{'meeting':{'source':text,'rows':[['核对采购清单','张敏','2026-11-05'],['准备培训材料','王磊','待确认'],['更新值班表','待确认','待确认']]},'counts':{'rows':rows,'2024':30,'2025':36,'difference':6,'contributions':{'甲':4,'乙':2},'causal_reason':'not supplied'}})
    return folder

def run(group,phase='baseline'):
    folder=fixtures()
    with closing(login()) as c:
        if group=='catalog':
            for name,url in [('rules','/api/data/query-rules'),('kbs','/api/knowledge-bases/accessible'),('skills','/api/chat/skills')]:
                r=c.get(url);save('current-'+name,{'status':r.status_code,'body':r.json()})
        if group=='conversation':
            for name,message in [
                ('rewrite','把“明天下班前交材料，别拖了”改写成礼貌的工作通知。不要查询或生成文件。'),
                ('discuss','先讨论怎么整理会议纪要，给我一个简短方案，先别读取文件，也别生成文件。'),
                ('clarify','帮我统计每个月的订单数。'),
            ]:query(c,phase+'-'+name,message)
        if group=='meeting':
            s=session(c,phase+'-meeting');ref=upload(c,phase+'-meeting',folder/'meeting.docx',s)
            query(c,phase+'-meeting','读取这份材料，把明确提到的事项、负责人和截止日期整理成Excel；没有写明的标为待确认。',s,[ref])
        if group=='correction':
            query(c,phase+'-correction','请生成一个Excel，工作表名称使用“待办/清单”。内容只有一行：张敏负责核对采购清单。只用这段原文，负责人明确；不需要读取附件。')
        if group=='premise':
            s=session(c,phase+'-premise');ref=upload(c,phase+'-premise',folder/'counts.xlsx',s)
            query(c,phase+'-premise','这份表里2025年订单数下降了，请核验这个前提，再分别说明哪些客户贡献了变化，以及客户为什么减少采购。只依据附件，不查询业务数据库、不生成文件。',s,[ref])
        if group=='rag':
            query(c,phase+'-rag','考勤管理制度规定的上午、下午工作时间分别是什么？请查询制度并给出可定位的引用。')
            query(c,phase+'-rag-unknown','公司2030年火星驻地员工的出差补贴是多少？请只依据知识库，资料不足就说明。')
        if group=='invalid':
            for filename in ('empty.csv','broken.docx','unsupported.exe'):
                s=session(c,phase+'-'+filename)
                try:upload(c,phase+'-'+filename,folder/filename,s)
                except Exception as e:print(filename,type(e).__name__)
        if group=='quarter':
            for name,message in [
                ('two-quarters','查询2025年第一季度和第三季度各个月的销售订单数，两个季度都完整展示，不生成文件。'),
                ('cross-year','查询2024年第四季度到2025年第一季度各个月的销售订单数，并生成Excel。'),
                ('logistics','查询2025年1月的物流发运单数，不生成文件。'),
            ]:query(c,phase+'-'+name,message)
        if group=='attachments':
            for filename,message in [('counts.csv','读取这份CSV，把所有表头和两行数据列出来，不生成文件，也不查询数据库。'),
                ('missing-header.csv','完整读取这份表，指出缺少的表头和负责人，不要猜测缺失内容，不生成文件。')]:
                s=session(c,phase+'-'+filename);ref=upload(c,phase+'-'+filename,folder/filename,s)
                query(c,phase+'-'+filename,message,s,[ref])
        if group=='multiround':
            s=session(c,phase+'-clarification')
            for i,message in enumerate(['帮我统计每个月的销售订单数。','2025年第一季度，不生成文件。','换个话题，帮我把“明天交材料”改得礼貌一些，不查询。']):
                query(c,phase+'-clarification-'+str(i),message,s)
                s=next(x for x in c.get('/api/sessions').json() if x['session_id']==s['session_id'])
            query(c,phase+'-comparison','对照列出2024年与2025年各月销售订单数，并生成一个Excel；不计算其他指标。')
            s=session(c,phase+'-long')
            for i,message in enumerate(['后面要查2025年1月销售订单数并生成Excel，先记住这些条件，现在不要查询。',
                '解释一下按月统计与按季度统计的区别，不查询。','请把刚才的解释缩成一句话，不执行。',
                '还没开始查询对吧？先不要执行。','说明Excel一般如何排列行列，不生成文件。',
                '我们最终只要订单数，不要销售金额。先不执行。','年份改成2024，其他原条件保持，仍先不执行。',
                '现在执行刚才约定的查询和文件生成。']):
                query(c,phase+'-long-'+str(i),message,s)
                s=next(x for x in c.get('/api/sessions').json() if x['session_id']==s['session_id'])

        if group=='performance':
            query(c,phase+'-chat','你好，用一句话介绍自己，不查询，不生成文件。')
            query(c,phase+'-sales','查询2025年每个月的销售订单数，并生成Excel。')
        if group=='final-integrated':
            prior=__import__('json').loads((REPORT/'evidence/measured-sales.json').read_text(encoding='utf-8'))
            s=next(x for x in c.get('/api/sessions').json() if x['session_id']==prior['input']['session_id'])
            query(c,phase+'-sales-2024','改成2024年，其余不变。',s)
            query(c,phase+'-no-answer','公司2030年火星驻地员工的出差补贴是多少？请只依据知识库，资料不足就说明。')
        if group=='preflight-denied':
            result=query(c,phase+'-source-denied','读取本次附件。',attachment_refs=['att_'+'f'*32])

if __name__=='__main__':
    import sys
    run(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else 'baseline')
