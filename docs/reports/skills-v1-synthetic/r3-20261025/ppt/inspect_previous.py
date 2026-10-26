"""Zero-model, read-only evidence from the exact installed official resources and old bytes."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
from zipfile import ZipFile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "scripts")]
from app.infrastructure.storage.office_artifacts import inspect_office_bytes
from skills_v1_real_agent_probe import pptx_geometry

IMAGE = "sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38"


def main():
    output = Path(__file__).parent
    result_file = output / "previous-inspection.json"
    assert not result_file.exists(), "Do not replace frozen evidence"
    command = """import base64,json,hashlib
from pathlib import Path
m=json.load(open('/opt/enterprise-office/manifest.json'))
skill=next(base64.b64decode(f['data']).decode() for f in m['skill_files'] if f['path']=='office-pptx/SKILL.md')
p,=Path('/opt/dsh-resources').glob('**/pptx/util.py')
u=p.read_text()
print(json.dumps({'sdk_version':m['sdk_version'],'skill':skill,'skill_sha256':hashlib.sha256(skill.encode()).hexdigest(),'util_path':str(p),'util':u,'util_sha256':hashlib.sha256(u.encode()).hexdigest()}))
"""
    response = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--read-only",
        "--entrypoint", "python", IMAGE, "-"], input=command, text=True, capture_output=True,
        timeout=30, check=True)
    resources = json.loads(response.stdout)
    (output / "official-office-pptx-SKILL.md").write_text(resources.pop("skill"), encoding="utf-8")
    (output / "official-pptx-util.py.txt").write_text(resources.pop("util"), encoding="utf-8")
    previous_root = ROOT / "docs/reports/skills-v1-synthetic/r2-targeted-20261024"
    bad = (previous_root / "multipage-source-report/admin-trial-inspection/result.pptx").read_bytes()
    try:
        inspect_office_bytes(bad, "pptx")
        raise AssertionError("Bad sample accepted")
    except ValueError as error:
        rejected = str(error)
    good_report = json.loads((ROOT / "docs/reports/skills-v1-synthetic/managed-real-agent-pptx/verification.json").read_text('utf-8'))
    good_artifact, = good_report["employee"]["artifacts"]
    good_path, = (Path(good_report["validation_workspace"]) / "office/.artifacts_r").rglob(good_artifact["sha256"])
    good = good_path.read_bytes()
    assert sha256(good).hexdigest() == good_artifact["sha256"]
    assert sha256(inspect_office_bytes(good, "pptx").encode()).hexdigest() == good_artifact["verified_content_hash"]
    old = json.loads((previous_root / "multipage-source-report/verification.json").read_text('utf-8'))
    with ZipFile(__import__('io').BytesIO(bad)) as archive:
        positions = []
        ns = {'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
        for name in archive.namelist():
            if not name.startswith('ppt/slides/slide') or not name.endswith('.xml'):
                continue
            for shape in ET.fromstring(archive.read(name)).findall('.//p:sp', ns):
                offset = shape.find('.//a:xfrm/a:off', ns)
                if offset is not None:
                    positions.append({'part':name,'x':int(offset.get('x')),'y':int(offset.get('y'))})
    result = {'model_calls':0,'image':IMAGE,'official_resources':resources,
        'bad':{'sha256':sha256(bad).hexdigest(),'current_rejection':rejected,
               'geometry':pptx_geometry(bad),'positions':positions},
        'old_good':{'sha256':sha256(good).hexdigest(),'current_admission':'accepted'},
        'historical_tool_arguments':'not_retained_cannot_identify_exact_original_script_line',
        'historical_turns':[{'phase':t['phase'],'tools':t.get('tool_names'),
            'errors':t.get('tool_error_types',[]),'seconds':t.get('elapsed_seconds')}
            for t in old['model_turns']],
        'reason':'body_geometry_outside_slide; installed_Inches_converts_numeric_inches_to_EMU_and_Pt_also_returns_EMU',
        'experiment':{'change':'PPTX-only authoring instructions use returned Python, single unit conversion and one body box per source/page',
            'unchanged':['sources','public verification','approved model','official Agent','image','16 calls','240 task seconds','60 binding seconds'],
            'stop':'one admin trial and one employee attempt; no blind retry; keep any failure'}}
    result_file.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'bad':rejected,'old_good':'accepted','model_calls':0,'evidence':str(result_file)}))


if __name__ == '__main__':
    main()
