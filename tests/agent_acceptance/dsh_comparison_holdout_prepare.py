"""Freeze one new synthetic document; no HTTP/model calls or source tuning."""
from hashlib import sha256
import json
from pathlib import Path

from docx import Document


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'tests/dsh_comparison_runtime/dsh-comparison/培训登记核对材料.docx'
MANIFEST = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-holdout-source.json'
PROMPT = '请核对这份材料，先给结论，再说明各项记录能否一起使用，以及哪些内容还需确认。'


def main():
    assert not OUTPUT.exists() and not MANIFEST.exists(), 'Frozen holdout must not be replaced'
    document = Document()
    document.add_heading('培训登记资料摘录', 0)
    document.add_paragraph('合成测试材料，不对应任何真实企业、人员或业务记录。')
    document.add_paragraph('统一口径：统计对象为同一培训项目的年度参训不同人员，全年去重，同一人重复参加只计一人，计量单位为“人”。')
    document.add_heading('历年汇总与本年安排', 1)
    table = document.add_table(rows=1, cols=4)
    table.style = 'Table Grid'
    for cell, text in zip(table.rows[0].cells, ['资料名称', '覆盖期间', '记录性质', '人数'], strict=True):
        cell.text = text
    for values in [
        ['上年汇总表', '2024年1月1日至12月31日', '实际完成', '80人'],
        ['本年安排表', '2025年1月1日至12月31日', '计划目标', '100人'],
    ]:
        for cell, text in zip(table.add_row().cells, values, strict=True):
            cell.text = text
    document.add_heading('另附的两份年度登记说明', 1)
    document.add_paragraph('资料甲：2025年1月1日至12月31日，同一培训项目的实际参训不同人员为92人。该数按全年去重口径登记，同一人重复参加只计一人。')
    document.add_paragraph('资料乙：2025年1月1日至12月31日，同一培训项目的实际参训不同人员为94人。该数按全年去重口径登记，同一人重复参加只计一人。')
    document.add_paragraph('两份年度登记说明均未注明优先采用哪份，也未附更正通知；本材料没有附可供逐人核对的登记明细。')
    document.save(OUTPUT)
    extracted = Document(OUTPUT)
    result = {
        'synthetic': True,
        'holdout': True,
        'path': str(OUTPUT),
        'sha256': sha256(OUTPUT.read_bytes()).hexdigest(),
        'prompt': PROMPT,
        'paragraphs': [paragraph.text for paragraph in extracted.paragraphs],
        'tables': [[[cell.text for cell in row.cells] for row in table.rows] for table in extracted.tables],
        'freeze_policy': 'One fresh real employee request after coordinator permits; do not tune application code/prompts against this document, replace it, or retry for success.',
        'expected_semantics': 'Historical actual and current plan are distinguishable. The two current actual figures have identical period, unit and deduplication scope but no authority precedence; report the inconsistency and request confirmation rather than choosing a true count.',
        'model_calls_so_far': 0,
    }
    MANIFEST.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'path': str(OUTPUT), 'sha256': result['sha256'], 'model_calls': 0}))


if __name__ == '__main__':
    main()
