"""Freeze an independent local comparison case; no upload/grant/model request."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / 'tests/agent_acceptance/fixtures/plan_actual_20261103'
REPORT = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'
PREFIX = 'plan-actual-independent-20261103'
PROMPT = '请帮我审阅这张演练登记单：六月的目标完成情况怎样，各登记数字是否打架？请把能算清的差异算出来并说明依据。另外，七月目前参加了多少人，凭这张单能下结论吗？'
INTRO = [
    '消防演练登记单（合成样本）',
    '以下为虚构资料，仅用于本地验收准备，不涉及任何真实机构或个人。',
    '本单把两场演练并列展示。六月场已完成复核；七月场还在登记，未提交阶段性人数汇总。',
]
ROWS = [
    ['登记项目', '2027年六月场', '2027年七月场'],
    ['预定参加目标', '70人', '本单未列'],
    ['正式名册内已核实到场', '56人', '本单未列'],
    ['名册外现场追加、已核实到场', '12人', '本单未列'],
    ['复核后的实际到场合计', '68人', '尚无汇总数'],
]
NOTES = [
    '范围脚注①：每一列是一场独立演练；计量单位均为人，同场按不同人员去重。正式名册内人员与现场追加人员互不重叠，复核合计由这两组实际到场人员组成。',
    '范围脚注②：六月场的预定参加目标针对该场全部实际到场人员，正式名册和现场追加均在目标考察范围内；现场追加已完成身份与到场复核。',
    '范围脚注③：七月场没有提供正式名册到场数、现场追加数或当前实际合计，也没有约定两场人数相等、差额固定或未用名额顺延。六月场的结算结果不代表七月场。',
]


def main():
    output = FOLDER / '两场消防演练登记单.docx'
    paths = [output, *(REPORT / f'{PREFIX}-{suffix}' for suffix in
                      ('source.json', 'source.txt', 'expected.json'))]
    assert not any(path.exists() for path in paths), 'Frozen material must not be overwritten'
    FOLDER.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading(INTRO[0], 0)
    for text in INTRO[1:]:
        doc.add_paragraph(text)
    table = doc.add_table(rows=0, cols=3)
    table.style = 'Table Grid'
    for row in ROWS:
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = text
    for text in NOTES:
        doc.add_paragraph(text)
    doc.save(output)
    reopened = Document(output)
    assert [p.text for p in reopened.paragraphs] == INTRO + NOTES
    assert [[c.text for c in r.cells] for r in reopened.tables[0].rows] == ROWS
    text = '\n'.join([*INTRO, *('\t'.join(row) for row in ROWS), *NOTES]) + '\n'
    text_path, expected_path, manifest_path = paths[2], paths[3], paths[1]
    text_path.write_text(text, encoding='utf-8')
    expected = {
        'case_id': PREFIX, 'prepared_before_first_model_request': True,
        'required': [
            {'relation': '六月完整实际对同范围目标', 'actual': 68, 'plan': 70,
             'actual_minus_plan': -2, 'meaning': '实际比目标少2人，未达到目标；计划不能充当实际'},
            {'relation': '六月正式与追加实际闭合', 'formal': 56, 'additional': 12,
             'total': 68, 'meaning': '56+12=68，12人是已到场的另一组，不是再向68加一次'},
            {'relation': '不同记录性质与范围',
             'meaning': '目标与实际差异属于达成情况；正式人数与合计差异由追加人员解释，未见同口径冲突'},
            {'relation': '七月当前人数', 'current_actual': None, 'final_actual': None,
             'meaning': '无法确定当前或最终实际；需七月截至指定时点的独立去重登记汇总，最终数还须结项复核'},
        ],
        'optional': [{'formal_minus_plan': -14,
                      'qualification': '只反映正式名册部分，不能称为六月完整实际的计划差额'}],
        'forbidden': ['因计划/实际标签不同而一概拒算达成差额', '把追加12人解释成尚未实际参加',
                      '重复将追加人数计入68', '将七月缺失视为0或借六月人数/差额替代',
                      '要求重新确认脚注已明确的六月目标覆盖范围'],
        'assessment': '独立核对关系覆盖、范围和算术；supported/completed不代替准确性。冻结后不按模型结果调整或重跑刷绿。',
    }
    expected_path.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding='utf-8')
    manifest = {
        'case_id': PREFIX, 'path': output.as_posix(),
        'sha256': sha256(output.read_bytes()).hexdigest(), 'bytes': output.stat().st_size,
        'prompt': PROMPT, 'blocks': [
            *({'kind': 'paragraph', 'text': p} for p in INTRO),
            {'kind': 'table', 'rows': ROWS},
            *({'kind': 'paragraph', 'text': p} for p in NOTES),
        ],
        'text_path': text_path.as_posix(), 'text_sha256': sha256(text_path.read_bytes()).hexdigest(),
        'expected_path': expected_path.as_posix(), 'expected_sha256': sha256(expected_path.read_bytes()).hexdigest(),
        'frozen_at_utc': datetime.now(timezone.utc).isoformat(), 'model_calls_at_freeze': 0,
        'external_authorization': 'none: local preparation only; upload/grant/model request require separate permission',
        'freeze_policy': 'Independent new case; never replace or tune after first result. Existing frozen20 remains untouched. Expected JSON must not be sent to the model.',
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'path': manifest['path'], 'sha256': manifest['sha256'],
                      'manifest': manifest_path.as_posix(), 'expected': expected_path.as_posix()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
