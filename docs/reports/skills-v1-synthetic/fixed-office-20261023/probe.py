"""Re-run existing synthetic inputs through the pinned isolated Office adapter; no model."""
import asyncio
import hashlib
import io
import json
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'apps/api'))
from app.domain.agent_run.budget import ExecutionCancellation
from app.infrastructure.office_dsh_executor import DshOfficeRuntime
from docx import Document
from openpyxl import load_workbook
from PIL import Image
import fitz

OUT = Path(__file__).resolve().parent
SOURCE = ROOT / 'apps/api/.dsh-validation/office-native-synthetic'
IMAGE = 'sha256:641e4ac7070712beb15617b8230dddc17fc56511ed94ea4c095f0f4b10d16939'

def digest(data):
    return hashlib.sha256(data).hexdigest()

async def main():
    report = {'started_at': datetime.now().astimezone().isoformat(), 'image': IMAGE,
              'model_calls': 0, 'synthetic_only': True, 'steps': [], 'status': 'running'}
    runtime = DshOfficeRuntime(IMAGE, namespace='fixed-office-20261023')
    try:
        manifest = runtime.manifest()
        operations = runtime.operations(SimpleNamespace(resource_hashes=manifest['resource_hashes']))
        inputs = {}
        for kind in ('docx', 'xlsx'):
            data = (SOURCE / f'input.{kind}').read_bytes()
            inputs[kind] = data
            (OUT / f'input.{kind}').write_bytes(data)
        report['input_hashes'] = {kind: digest(data) for kind, data in inputs.items()}
        text = '\n'.join(p.text for p in Document(io.BytesIO(inputs['docx'])).paragraphs)
        assert 'Synthetic delivery amount: 150 CNY' in text
        sheet = load_workbook(io.BytesIO(inputs['xlsx']), data_only=False).active
        assert [sheet[f'A{i}'].value for i in (1, 2, 3)] == [100, 50, '=SUM(A1:A2)']
        assert load_workbook(io.BytesIO(inputs['xlsx']), data_only=True).active['A3'].value is None
        jobs = [('docx_pdf', lambda: operations.convert(inputs['docx'], 'docx', cancellation=ExecutionCancellation())),
                ('xlsx_recalculate', lambda: operations.recalculate(inputs['xlsx'], cancellation=ExecutionCancellation())),
                ('docx_preview', lambda: operations.render_images(inputs['docx'], 'docx', cancellation=ExecutionCancellation()))]
        for name, operation in jobs:
            started = datetime.now().astimezone()
            result = await operation()
            assert result.source_sha256 == digest(inputs['xlsx' if name == 'xlsx_recalculate' else 'docx'])
            files = []
            for index, item in enumerate(result.files):
                assert digest(item.data) == item.sha256
                target = OUT / f'{name}-{index + 1}.{item.format}'
                target.write_bytes(item.data)
                details = {'file': target.name, 'sha256': item.sha256, 'bytes': len(item.data),
                           'backend': item.backend, 'missing_fonts': item.missing_fonts}
                if item.format == 'pdf':
                    with fitz.open(stream=item.data, filetype='pdf') as pdf:
                        actual = '\n'.join(page.get_text() for page in pdf)
                        assert 'Synthetic delivery amount: 150 CNY' in actual
                        details['pages'] = len(pdf)
                        details['expected_fact_present'] = True
                        (OUT / 'pdf-extracted-text.txt').write_text(actual, encoding='utf-8')
                elif item.format == 'xlsx':
                    actual = load_workbook(io.BytesIO(item.data), data_only=True).active
                    formulas = load_workbook(io.BytesIO(item.data), data_only=False).active
                    assert [actual[f'A{i}'].value for i in (1, 2, 3)] == [100, 50, 150]
                    assert formulas['A3'].value == '=SUM(A1:A2)'
                    details.update(value=150, formula_preserved=True)
                elif item.format == 'png':
                    with Image.open(io.BytesIO(item.data)) as image:
                        image.load()
                        assert image.format == 'PNG' and min(image.size) > 0
                        details['dimensions'] = list(image.size)
                files.append(details)
            assert files
            report['steps'].append({'name': name, 'passed': True, 'files': files,
                                    'elapsed_seconds': (datetime.now().astimezone() - started).total_seconds()})
        assert all((SOURCE / f'input.{kind}').read_bytes() == data for kind, data in inputs.items())
        report['original_inputs_unchanged'] = True
        report['status'] = 'passed_fixed_operations_only'
    except Exception as error:
        report.update(status='failed', error_type=type(error).__name__, error=str(error))
        raise
    finally:
        remaining = subprocess.run(['docker', 'ps', '-a', '--filter',
            f'label=enterprise-rag.office.derivative={runtime.namespace}', '--format', '{{.ID}}'],
            check=True, capture_output=True, text=True).stdout.strip()
        report['remaining_probe_containers'] = remaining.splitlines()
        report['finished_at'] = datetime.now().astimezone().isoformat()
        (OUT / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=True))
        assert not remaining

if __name__ == '__main__':
    if sys.flags.optimize:
        raise SystemExit('Assertions required')
    asyncio.run(main())
