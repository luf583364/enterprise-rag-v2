"""Check report navigation/encoding and preserve the reviewed source checkpoint."""
import datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote

ROOT=Path(__file__).resolve().parents[4]
OUT=Path(__file__).resolve().parent.parent


def main():
    # Correct only this audit's text damaged by the Windows pipe encoding, never source files.
    for name in ['01-inventory-baseline.md','03-core-chains.md']:
        p=OUT/name
        p.write_text('\n'.join(line for line in p.read_text('utf8').splitlines() if not line.startswith('????'))+'\n',encoding='utf8')
    notes={
        '01-inventory-baseline.md':'结束检查补充：15个已有文件相对b01变化（8生产、6测试、1合同）。两时点hash保留；相关卡片已补核，不能据此认定修改作者或全部运行影响。API逐支核心卡片覆盖12/309，其余handler与直接调用可导航但未逐支深读。',
        '03-core-chains.md':'过程偏差：S10纯parser探针在场景JSON冻结前执行，随后如实登记；S01～03在冻结后运行。4个parser输入和3个检索回放合计按7个输入保守记账，失败不扣除。初版场景JSON的中文经PowerShell管道损坏，已按记录的原场景恢复；实际回放脚本是UTF-8且执行了原问，未重跑以掩盖过程差异。'}
    for name,note in notes.items():
        p=OUT/name;s=p.read_text('utf8')
        if note not in s:p.write_text(s+'\n'+note+'\n',encoding='utf8')
    replacements={
        '02-actual-architecture.md': [('审计过程中bounded_chat_agent另发生内容变更','结束快照发现15个既有文件内容变化，相关核心卡片另做补核')],
        '03-core-chains.md': [('两处源码漂移另列','源码漂移与补核版本另列')],
        '05-issues-and-work-packages.md': [('审计期两个聊天相关文件还发生内容漂移','审计期结束快照发现15个既有文件内容漂移（8生产、6测试、1合同）')]}
    for name,pairs in replacements.items():
        p=OUT/name;s=p.read_text('utf8')
        for a,b in pairs:s=s.replace(a,b)
        p.write_text(s,encoding='utf8')
    # Freeze only code referenced by the reports, not .env, live data, secrets or credentials.
    paths=set();broken=[];bad_lines=[]
    for md in list(OUT.glob('*.md'))+list((OUT/'functions').glob('*.md')):
        content=md.read_text('utf8')
        assert '\ufffd' not in content and '????' not in content,md
        for target in re.findall(r'\]\(([^)]+)\)',content):
            if target.startswith(('https://','http://','#')):continue
            raw=unquote(target.split('#')[0]);p=(md.parent/raw).resolve()
            if not p.exists():broken.append(dict(document=md.name,target=target));continue
            if p.is_file() and p.is_relative_to(ROOT/'apps') and '.venv' not in p.parts and 'node_modules' not in p.parts:
                paths.add(p)
            match=re.search(r'#L(\d+)$',target)
            if match and p.is_file() and int(match.group(1))>len(p.read_text('utf-8-sig').splitlines()):bad_lines.append(dict(document=md.name,target=target))
    snapshot=ROOT/'.tmp/verification/architecture-audit-20261112/source-checkpoint-01'
    records=[]
    for p in sorted(paths):
        rel=p.relative_to(ROOT);dest=snapshot/rel;data=p.read_bytes()
        if dest.exists():
            # A checkpoint is immutable. Preserve old snapshot if another task moved the live source.
            matches=dest.read_bytes()==data
        else:
            dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data);matches=True
        records.append(dict(path=rel.as_posix(),snapshot=dest.relative_to(ROOT).as_posix(),snapshot_sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),disk_sha256=hashlib.sha256(data).hexdigest(),matches_at_check=matches))
    (OUT/'evidence/source-checkpoint.json').write_text(json.dumps(dict(at=datetime.datetime.now(datetime.timezone.utc).isoformat(),scope='Only source referenced by this report; not original b01 and not proof of process-loaded code',files=records),ensure_ascii=False,indent=2),encoding='utf8')
    # Source reference indexes are independently verified against existence; symbols can drift as recorded.
    validation=dict(checked_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),broken_links=broken,out_of_bounds_source_lines=bad_lines,source_checkpoint_files=len(records),encoding_checked=True,tests='3 current read-only planner queries plus 4 pure parser cases; no whole test suite',limits='Line-range validity is not semantic correctness; runtime source identity remains unconfirmed')
    (OUT/'evidence/report-validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf8')
    assert not broken and not bad_lines,validation
    print(json.dumps(validation,ensure_ascii=True))


if __name__=='__main__':main()
