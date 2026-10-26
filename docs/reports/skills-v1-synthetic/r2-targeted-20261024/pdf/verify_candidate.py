"""Zero-model isolated candidate verification; never mutates original task pins."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / 'apps/api'))
import fitz
from app.application.office_skill_delivery import _xlsx_pdf_cells_match
from app.infrastructure.office_dsh_executor import DshOfficeRuntime
from app.domain.agent_run.budget import ExecutionCancellation

IMAGE = 'sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38'

async def main():
    runtime = DshOfficeRuntime(IMAGE)
    manifest = runtime.manifest()
    output = Path(__file__).parent / 'v5'
    output.mkdir(exist_ok=True)
    (output / 'candidate-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    operations = runtime.operations(SimpleNamespace(resource_hashes=manifest['resource_hashes']))
    sources = [(name, ROOT / 'docs/reports/skills-v1-synthetic/r2-closeout-20261024' / source / 'result.xlsx')
               for name, source in [('multi','multi-employee-transport'), ('reconcile','reconcile-mixed')]]
    sources.append(('selection', Path(__file__).parent / 'v2/copy-trial-http/result-selection.xlsx'))
    assert manifest['resource_hashes']['office-worker.py'] == sha256((ROOT / 'scripts/skills_v1_office_operations.py').read_bytes()).hexdigest()
    assert manifest['resource_hashes']['agent-worker.py'] == sha256((ROOT / 'scripts/skills_v1_dsh_agent_worker.py').read_bytes()).hexdigest()
    for name, path in sources:
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        converted = await operations.convert(data, 'xlsx', cancellation=ExecutionCancellation())
        rendered = await operations.render_images(data, 'xlsx', cancellation=ExecutionCancellation())
        folder = output / name
        folder.mkdir(exist_ok=True)
        (folder / 'result.pdf').write_bytes(converted.files[0].data)
        with fitz.open(stream=converted.files[0].data, filetype='pdf') as document:
            matched = _xlsx_pdf_cells_match(data, document)
            pages = len(document)
            glyphs = [sum(not c['c'].isspace() for b in p.get_text('rawdict')['blocks'] for l in b.get('lines',()) for s in l['spans'] for c in s['chars']) for p in document]
            for index, page in enumerate(document, 1):
                page.get_pixmap(matrix=fitz.Matrix(1.2, 1.2)).save(folder / f'pdf-page-{index}.png')
        for index, file in enumerate(rendered.files, 1):
            (folder / f'native-page-{index}.png').write_bytes(file.data)
        result = dict(image=IMAGE, model_calls=0, source_sha256=digest, source_unchanged=path.read_bytes()==data,
            pdf_sha256=converted.files[0].sha256, pdf_all_page_cells_and_glyphs_match=matched,
            pdf_pages=pages, page_nonwhitespace_glyphs=glyphs, native_png_pages=len(rendered.files),
            native_png_sha256=[f.sha256 for f in rendered.files],
            source_identity_bound=converted.source_sha256==rendered.source_sha256==digest)
        (folder / 'verification.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result), flush=True)

if __name__ == '__main__':
    asyncio.run(main())
