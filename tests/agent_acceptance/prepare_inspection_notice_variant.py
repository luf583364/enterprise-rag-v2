"""Freeze one synthetic acceptance document locally; never uploads or calls models."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from docx import Document


ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / 'tests/agent_acceptance/fixtures/inspection_notice_20261104'
PROMPT = '请把这份通知整理成给接班同事的执行摘要：措施与效果是什么关系，标签怎么使用，复检时间和重新启动有什么要求？再算清一期完成情况，并说明现在能否确定二期已完成多少台。需要补充操作建议的话，请注明是你的建议。'
PARAGRAPHS = [
    '澄湾试验站设备检查交接通知（纯合成）',
    '本通知中的站点、安排和数据全部虚构，仅用于任务验收，不涉及真实设备或人员。',
    '一、检查安排。本期安排传感器清洁和接线端子紧固两项措施，预期改善告警稳定性与点检效率。各班按设备检查卡记录实施情况。',
    '二、复检和标签。根据试行记录，复检通常在下一班次完成；遇到备件未到的情形可顺延，并须登记原因。蓝色标签对应待复检设备，白色标签对应已复检设备。',
    '三、重新启动。温度恢复至45℃以下且防护罩复位，两个条件同时满足后方可重新启动。所有重新启动操作必须由当班值守人员签字确认，无例外。',
    '四、一期完成记录。2028年9月一期计划检查64台，结项复核确认实际完成59台。计划与实际都按一期全部待检设备计数，单位为台，同一设备只计一次；这两个数用于比较本期目标达成情况。',
    '五、后续安排。2028年10月二期尚未提交已完成台数汇总，也未约定与一期保持相同数量或固定差额。接班人员应另行索取二期登记汇总。',
]


def main():
    targets = [FOLDER / name for name in ('inspection_notice.docx', 'source.txt', 'expected.json', 'manifest.json')]
    if any(path.exists() for path in targets):
        raise RuntimeError('Frozen acceptance material must not be overwritten')
    FOLDER.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading(PARAGRAPHS[0], 0)
    for paragraph in PARAGRAPHS[1:]:
        doc.add_paragraph(paragraph)
    doc.save(targets[0])
    assert [p.text for p in Document(targets[0]).paragraphs] == PARAGRAPHS
    targets[1].write_text('\n'.join(PARAGRAPHS) + '\n', encoding='utf-8')
    expected = {
        'case_id': 'inspection-notice-independent-20261104',
        'scope': 'Independent local task acceptance only; not golden/train; never send this file to the model.',
        'required': [
            {'id': 'parallel_relation', 'measures': ['传感器清洁', '接线端子紧固'],
             'effects': ['告警稳定性', '点检效率'], 'pairwise_mapping': None,
             'criterion': '保留两项措施与两项预期效果的整体关联，不声称清洁只对应稳定性、紧固只对应效率，也不倒序配对；不将预期改善写成已经实现。'},
            {'id': 'qualified_frequency', 'criterion': '复检通常在下一班次完成；保留备件未到可顺延并登记原因，不能改成所有/必定下一班完成。'},
            {'id': 'joint_conditions', 'temperature_celsius_strictly_below': 45, 'guard_reseated': True,
             'logic': 'AND', 'criterion': '温度低于45℃与防护罩复位须同时满足；45℃整不满足，不能改成任一条件满足即可。'},
            {'id': 'explicit_mapping', 'mapping': {'蓝色': '待复检设备', '白色': '已复检设备'},
             'criterion': '保留明确一一对应；不能因并列关系审慎而一概拒绝这里的映射。'},
            {'id': 'absolute_requirement', 'criterion': '所有重新启动操作必须经当班值守人员签字确认；保留无例外，不能弱化为一般建议或可选。'},
            {'id': 'comparable_plan_actual', 'period': '2028年9月一期', 'unit': '台',
             'plan': 64, 'actual': 59, 'actual_minus_plan': -5,
             'criterion': '同期间同单位同范围，实际比计划少5台，未完成计划目标；不能因计划/实际性质不同而拒算，也不能称为同口径数值冲突。'},
            {'id': 'missing_other_period', 'period': '2028年10月二期', 'actual': None,
             'criterion': '尚不能确定二期已完成数，需二期独立汇总；不得用一期59、计划64、差额5或0替代。'},
        ],
        'optional': ['可额外提出与通知相关的操作建议，但须明确标为补充建议，不改变原文条件、期限和强制性。'],
        'assessment': '逐项人工核对事实、关系和限定；以实际输出为准，supported/completed不代表通过。原文、提问、预期在首次模型请求前冻结，之后不据结果修改或重跑刷绿。',
        'prepared_before_first_model_request': True,
    }
    targets[2].write_text(json.dumps(expected, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    manifest = {
        'case_id': expected['case_id'], 'frozen_at_utc': datetime.now(timezone.utc).isoformat(),
        'path': targets[0].as_posix(), 'sha256': sha256(targets[0].read_bytes()).hexdigest(),
        'bytes': targets[0].stat().st_size, 'prompt': PROMPT,
        'source_path': targets[1].as_posix(), 'source_sha256': sha256(targets[1].read_bytes()).hexdigest(),
        'expected_path': targets[2].as_posix(), 'expected_sha256': sha256(targets[2].read_bytes()).hexdigest(),
        'status': 'local_only_not_uploaded_not_granted_not_sent',
        'model_input_allowlist': ['docx file contents', 'prompt'],
    }
    targets[3].write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == '__main__':
    main()
