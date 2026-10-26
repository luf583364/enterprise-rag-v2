"""One approved maintenance window; no general management endpoint."""
import ctypes
from ctypes import wintypes as w
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import psutil

ROOT = Path('E:/TraeWorkStation/enterprise-rag-v2')
OUT = Path(__file__).resolve().parent
TARGET = ROOT / 'artifacts/r2-release/target-20261025-r3-v3'
sys.path.insert(0, str(ROOT / 'scripts/release'))
import office_maintenance_bundle as bundle


def write(name, record):
    (OUT / name).write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')


def now():
    return datetime.now(UTC).isoformat()


def preflight():
    previous = json.loads((OUT / 'preflight-processes.json').read_text())
    for old in previous['processes']:
        process = psutil.Process(old['pid'])
        assert process.create_time() == old['create_time'], 'PID identity changed'
        assert process.cmdline() == old['cmdline'], 'launch command changed'
    manifest = json.loads((TARGET / 'manifest.json').read_text())
    assert bundle.digest(TARGET / 'manifest.json') == 'aa2f2c2c80d9bf0f81d95f554a0969374ff71e86401e93aff70c799804dccb0f'
    actual = {p: bundle.digest(ROOT / p) for p in bundle.source_paths(ROOT)}
    assert actual == manifest['files'], 'workspace drift; stop, do not overwrite'
    package = json.loads((OUT / 'preflight-packages.json').read_text())
    assert package['gate'] == 'passed'
    from dotenv import dotenv_values
    flags = {k: v for k, v in dotenv_values(ROOT / '.env').items() if k.startswith('FF_V2_') and v is not None}
    assert flags == manifest['configuration_whitelist'], 'flag drift'
    config = bundle.configuration_projection(ROOT / 'apps/api/config/application.local.yaml')
    assert hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest() == manifest['application_configuration_sha256']
    with sqlite3.connect((ROOT / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
        assert db.execute('select version_num from alembic_version').fetchall() == [('20261022_0059',)]
        assert db.execute("select count(*) from chat_sessions where active_correlation_id is not null and active_correlation_id<>''").fetchone()[0] == 0
        assert db.execute('select count(*) from managed_skill_runs').fetchone()[0] == 0, 'new Office task requires inspection'
        assert db.execute('select count(*) from report_runs').fetchone()[0] == 0
        assert db.execute('select count(*) from report_schedule_revisions where is_current=1').fetchone()[0] == 0
        allowed = {'ingestion_jobs': {'ready', 'failed', 'pending_activation', 'needs_ocr'},
                   'knowledge_base_change_jobs': {'succeeded', 'failed', 'cancelled'},
                   'chat_attachment_jobs': {'succeeded', 'failed', 'cancelled', 'expired'},
                   'report_jobs': {'ready', 'failed', 'cancelled'}}
        for table, terminal in allowed.items():
            assert {r[0] for r in db.execute(f'select distinct status from {table}')} <= terminal, table + ' has work'
        releases = list(db.execute('select activation_revision,state_payload from model_access_workspaces'))
        assert len(releases) == 1 and releases[0][0] == 6
        assert json.loads(releases[0][1])['active_release_id'] == 'b208a92474084ae497554a70959c4958'
    containers = subprocess.check_output(['docker', 'ps', '-q', '--filter', 'label=enterprise-rag.office.run'], text=True).strip()
    assert not containers, 'Office container requires ownership/cleanup inspection'
    for image in manifest['office_image_references']:
        actual_image = subprocess.check_output(['docker', 'image', 'inspect', image, '--format', '{{.Id}}'], text=True).strip()
        assert actual_image == image, 'exact image missing'
    connections = [c for c in psutil.net_connections(kind='tcp') if c.laddr and c.laddr.port == 5100]
    assert any(c.status == psutil.CONN_LISTEN and c.pid == 12068 for c in connections)
    assert all(c.status in {psutil.CONN_LISTEN, psutil.CONN_TIME_WAIT} for c in connections), 'client still connected'
    return {'checked_at': now(), 'source_sha256': manifest['source_sha256'], 'active_connections': 0,
            'active_database_work': 0, 'office_containers': [], 'model_activation_revision': 6,
            'database_revision': '20261022_0059', 'gate': 'passed'}


class Coord(ctypes.Structure):
    _fields_ = [('X', w.SHORT), ('Y', w.SHORT)]


class Rect(ctypes.Structure):
    _fields_ = [('Left', w.SHORT), ('Top', w.SHORT), ('Right', w.SHORT), ('Bottom', w.SHORT)]


class BufferInfo(ctypes.Structure):
    _fields_ = [('size', Coord), ('cursor', Coord), ('attributes', w.WORD), ('window', Rect), ('maximum', Coord)]


def status_lines(kernel):
    kernel.CreateFileW.restype = w.HANDLE
    handle = kernel.CreateFileW('CONOUT$', 0x80000000, 3, None, 3, 0, None)
    info = BufferInfo()
    try:
        if not kernel.GetConsoleScreenBufferInfo(w.HANDLE(handle), ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        start = max(0, info.cursor.Y - 100)
        count = (info.cursor.Y - start + 1) * info.size.X
        buffer = ctypes.create_unicode_buffer(count + 1)
        read = w.DWORD()
        if not kernel.ReadConsoleOutputCharacterW(w.HANDLE(handle), buffer, count, Coord(0, start), ctypes.byref(read)):
            raise ctypes.WinError(ctypes.get_last_error())
        text = buffer.value
        lines = [text[i:i + info.size.X].strip() for i in range(0, len(text), info.size.X)]
        # Retain lifecycle markers only, never business request bodies or arbitrary console text.
        markers = ['Shutting down', 'Waiting for connections to close', 'Waiting for background tasks',
                   'Waiting for application shutdown', 'Application shutdown complete',
                   'Finished server process', 'office shutdown unavailable error_type=',
                   'office derivative cleanup unavailable error_type=']
        return [line for line in lines if any(marker in line for marker in markers)]
    finally:
        kernel.CloseHandle(w.HANDLE(handle))


def console_operation(stop=False):
    checked = preflight()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.FreeConsole()
    if not kernel.AttachConsole(12068):
        raise ctypes.WinError(ctypes.get_last_error())
    handler_type = ctypes.WINFUNCTYPE(w.BOOL, w.DWORD)
    handler = handler_type(lambda _code: True)
    kernel.SetConsoleCtrlHandler(handler, True)
    try:
        identifiers = (w.DWORD * 16)()
        count = kernel.GetConsoleProcessList(identifiers, 16)
        members = set(identifiers[:count])
        assert 0 < count <= 16 and members == {12068, 24568, 39168, os.getpid()}, 'unexpected console member'
        record = {'checked': checked, 'console_without_inspector': sorted(members - {os.getpid()}),
                  'lifecycle_before': status_lines(kernel), 'signal_sent': False}
        if not stop:
            write('preflight-console.json', record)
            return record
        marker = OUT / 'stop-attempt.json'
        assert not marker.exists(), 'single stop signal only; no automatic retry'
        record['signal_requested_at'] = now()
        write(marker.name, record)
        if not kernel.GenerateConsoleCtrlEvent(1, 0):
            record['signal_error'] = ctypes.get_last_error()
            write('stop-result.json', record)
            raise ctypes.WinError(record['signal_error'])
        record['signal_sent'] = True
        record['signal'] = 'CTRL_BREAK_EVENT'
        deadline = time.monotonic() + 90
        while psutil.pid_exists(12068) and time.monotonic() < deadline:
            time.sleep(.2)
        record['finished_at'] = now()
        record['old_api_pid_exited'] = not psutil.pid_exists(12068)
        record['old_stub_pid_exited'] = not psutil.pid_exists(24568)
        record['lifecycle_after'] = status_lines(kernel)
        record['listener_released'] = not any(c.laddr and c.laddr.port == 5100 and c.status == psutil.CONN_LISTEN
                                             for c in psutil.net_connections(kind='tcp'))
        record['normal_shutdown_logged'] = any('Application shutdown complete' in s for s in record['lifecycle_after'])
        record['server_finished_logged'] = any('Finished server process' in s and '12068' in s for s in record['lifecycle_after'])
        record['cleanup_error_logged'] = any('unavailable error_type=' in s for s in record['lifecycle_after'])
        record['gate'] = 'passed' if (record['old_api_pid_exited'] and record['old_stub_pid_exited']
                         and record['listener_released'] and record['normal_shutdown_logged']
                         and record['server_finished_logged'] and not record['cleanup_error_logged']) else 'STOP_NO_FURTHER_SIGNAL'
        write('stop-result.json', record)
        return record
    finally:
        kernel.FreeConsole()


if __name__ == '__main__':
    assert sys.argv[1:] in [['inspect'], ['stop']]
    print(json.dumps(console_operation(sys.argv[1] == 'stop')))
