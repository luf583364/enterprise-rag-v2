"""Run the installed DSH against a copied document in a dedicated test directory."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
BASE = Path('C:/Users/19161/.codex/visualizations/2026/11/02/01a19b30-e4a1-7142-8be3-e8bf04a7ca28/dsh-task')
REPORT = ROOT/'docs/reports/agent-comprehensive-20261102/dsh-comparison-evidence'
CLI = 'E:/dsh-workplace/resources/runtime/cli/bin/dsh.cmd'
PROMPTS = [
    '请分析文件《视频总结.docx》。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。区分材料原有观点与你提出的补充建议。',
    '把上面的行动建议整理成一个 Excel 行动清单。包含主题、行动建议、具体做法、来源类型四列；来源类型区分“原文明确”和“补充建议”。给我可下载的文件。',
    '只保留表达能力提升相关内容，增加一列“完成标准”，其余列和格式保留，重新导出。',
]


def prepare():
    BASE.mkdir(exist_ok=True)
    REPORT.mkdir(exist_ok=True)
    shutil.copy2(ROOT/'data/chat_attachments/att_2e727ff7c00a4c568530e3db909f5f66/original.docx', BASE/'视频总结.docx')
    patch = f'''- id: credentials
  disabled: false
- id: authorization
  disabled: false
- id: deepseek-account
  disabled: false
  config:
    desktopPlatform: win32
- id: agent-default-model
  config:
    provider: deepseek-account
    model: deepseek-flash
    reasoningEffort: high
- id: session-persistence-jsonl
  config:
    root: {BASE.as_posix()}/sessions
- id: storage-json
  config:
    root: {BASE.as_posix()}/storages
- insert:
    - id: comparison-workspace-dependencies
      name: '@deepseek-ai/dsh-tool-workspace-dependencies'
      config:
        source: E:/dsh-workplace/resources/runtime/primary-runtime
        root: {BASE.as_posix()}/runtime
    - id: comparison-office
      name: '@deepseek-ai/dsh-skill-office'
      config:
        assetRoot: E:/dsh-workplace/resources/runtime/office-skills
        node: E:/dsh-workplace/resources/runtime/primary-runtime/dependencies/node/bin/node.exe
        cli: E:/dsh-workplace/resources/app.asar.unpacked/dsh/node_modules/@deepseek-ai/libreoffice-kit/lib/cli.js
'''
    (REPORT/'dsh-overlay.yaml').write_text(patch, encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare', action='store_true')
    parser.add_argument('--round', type=int, choices=(1, 2, 3))
    parser.add_argument('--session')
    args = parser.parse_args()
    if args.prepare:
        prepare()
        assert (BASE/'视频总结.docx').read_bytes() == (ROOT/'data/chat_attachments/att_2e727ff7c00a4c568530e3db909f5f66/original.docx').read_bytes()
        print('Prepared test copy and overlay')
    else:
        assert args.round is not None
        assert args.round == 1 or args.session
        command = [CLI, '--profile', 'headless', '--patch', str(REPORT/'dsh-overlay.yaml'), '--json']
        if args.session:
            command += ['--session-id', args.session]
        command += ['-']
        start = time.monotonic()
        process = subprocess.Popen(command, cwd=BASE, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8')
        try:
            stdout, stderr = process.communicate(PROMPTS[args.round-1], timeout=300)
        except subprocess.TimeoutExpired:
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
            stdout, stderr = process.communicate(timeout=10)
            (REPORT/f'dsh-round{args.round}.jsonl').write_text(stdout, encoding='utf-8')
            (REPORT/f'dsh-round{args.round}.stderr.txt').write_text(stderr, encoding='utf-8')
            (REPORT/f'dsh-round{args.round}-timeout.json').write_text(json.dumps({'status':'timeout','seconds':time.monotonic()-start}))
            raise
        (REPORT/f'dsh-round{args.round}.jsonl').write_text(stdout, encoding='utf-8')
        (REPORT/f'dsh-round{args.round}.stderr.txt').write_text(stderr, encoding='utf-8')
        summary = {'round':args.round,'seconds':time.monotonic()-start,'exit_code':process.returncode}
        (REPORT/f'dsh-round{args.round}-summary.json').write_text(json.dumps(summary), encoding='utf-8')
        print(json.dumps(summary))
