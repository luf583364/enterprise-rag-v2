"""Real-model missing-period control over the already authorized synthetic file."""
from contextlib import closing
import json
from pathlib import Path
from hashlib import sha256
import sys
from dsh_comparison_baseline import login, inspect_result, query
from dsh_comparison_permissions import grant_attachment
from client import REPORT, session, upload, save


if __name__ == '__main__':
    evidence = REPORT / 'evidence'
    prefix = sys.argv[1] if len(sys.argv) > 1 else 'dsh-comparison-integrated-missing'
    assert prefix.startswith('dsh-comparison-') and '/' not in prefix and '\\' not in prefix
    assert not (evidence / (prefix + '.json')).exists()
    previous = json.loads((evidence / 'dsh-comparison-integrated-readgap.json').read_text(encoding='utf-8'))
    with closing(login()) as client:
        if '--new-session' in sys.argv:
            original = json.loads((evidence / 'dsh-comparison-integrated-readgap-source.json').read_text(encoding='utf-8'))
            path = Path(original['path'])
            assert sha256(path.read_bytes()).hexdigest() == original['sha256']
            current = session(client, prefix)
            save(prefix + '-session', current)
            ref = upload(client, prefix, path, current)
            grant_attachment(client, ref, prefix)
            refs = [ref]
        else:
            current = next(item for item in client.get('/api/sessions').json()
                           if item['session_id'] == previous['input']['session_id'])
            refs = previous['input']['attachment_refs']
        wire = query(client, prefix, '这份材料能确认2025年实际完成了多少次设备点检吗？请按已有材料核对；如果没有对应实际记录，就明确说明不能确认及缺少什么，不要把其他年份或计划值当成答案，也不要反复查找没有新增信息的内容。', current, refs)
        inspect_result(client, prefix, wire, current)
