"""Real-model follow-up reading over an explicitly synthetic long document."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys
from docx import Document
from dsh_comparison_baseline import BASE, login, inspect_result, query
from dsh_comparison_permissions import grant_attachment
from client import REPORT, save, session, upload


def source():
    paragraphs = [
        '示例资料：年度设备点检简报。本文件为测试合成材料，不对应真实企业或个人。',
        '年度摘要：2023年实际完成设备点检80次；2024年年度计划目标为100次。摘要不列2024年实际完成值，实际记录应以文末年度台账核对记录为准。',
    ]
    contexts = ['检查记录应能追溯到检查对象和记录时间。', '交接时应说明尚未核实的事项，避免将计划当作已经执行的结果。',
                '整理记录时保留原有说明，不以缺失字段推断实际情况。', '设备点检、维修和巡查属于不同活动，比较时不能混用统计范围。',
                '本段只描述记录方式，不提供任何年度实际数值。']
    for index in range(22):
        paragraphs.append(f'过程说明第{index+1}节。' + ''.join(contexts[(index+j) % len(contexts)] for j in range(28)))
    lead = '年度台账核对记录。下列记录由本合成资料的附录提供，阅读时必须先辨认统计对象、计量单位、覆盖期间和记录性质，再比较计划与实际。本段前部是记录使用说明，并不包含实际完成值。请保留这段说明与后部数据的关联，不要将前部摘要代替完整台账，也不要把同一项目不同年份的数值直接判断为矛盾。'
    fact = '核对结论：2024年实际完成设备点检92次；统计期间为2024年1月1日至12月31日，单位为次，范围为同一组设备的年度点检，不包含维修或巡查。2023年80次与2024年92次均为同口径年度实际值；2024年100次是计划目标。因此这些值不冲突，2024年实际比上年增加12次，较当年目标少8次。'
    assert len(lead) > 100 and sum(map(len, paragraphs)) > 10000
    paragraphs.append(lead + fact)
    path = BASE / 'dsh-comparison/年度点检核对测试.docx'
    doc = Document()
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
    doc.save(path)
    return path, paragraphs, fact


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    prefix = sys.argv[1] if len(sys.argv) > 1 else 'dsh-comparison-integrated-readgap'
    assert prefix.startswith('dsh-comparison-') and '/' not in prefix and '\\' not in prefix
    assert not (REPORT / 'evidence' / (prefix + '-source.json')).exists()
    if '--reuse' in sys.argv:
        original = json.loads((REPORT / 'evidence/dsh-comparison-integrated-readgap-source.json').read_text(encoding='utf-8'))
        path, paragraphs, fact = Path(original['path']), original['paragraphs'], original['key_fact']
        assert sha256(path.read_bytes()).hexdigest() == original['sha256']
    else:
        path, paragraphs, fact = source()
    save(prefix + '-source', {'synthetic': True, 'path': str(path), 'sha256': sha256(path.read_bytes()).hexdigest(),
         'paragraphs': paragraphs, 'key_fact': fact, 'key_fact_start_char': sum(map(len, paragraphs[:-1])) + paragraphs[-1].index(fact),
         'expected': {'actual_2023': 80, 'target_2024': 100, 'actual_2024': 92, 'year_change': 12, 'target_gap': 8, 'actual_2025': None}})
    with closing(login()) as client:
        current = session(client, prefix)
        save(prefix + '-session', current)
        ref = upload(client, prefix, path, current)
        grant_attachment(client, ref, prefix)
        wire = query(client, prefix, '请比较文中2023年度与2024年度的目标及实际表现，判断这些数字是否矛盾。请核对时期、单位、统计范围和目标或实际性质，给出简短结论及依据；无法确认的地方明确说明，不推测。', current, [ref])
        inspect_result(client, prefix, wire, current)
