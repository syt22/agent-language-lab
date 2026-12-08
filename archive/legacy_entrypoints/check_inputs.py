#!/usr/bin/env python3
"""Read-only validation of the fixed implementation-pilot inputs."""
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
TASKS_FILE = PROJECT / 'config' / 'tasks.json'
MANIFEST_FILE = PROJECT / 'manifests' / 'input_manifest.json'
REQUIRED = {'uutils__coreutils-6377', 'caddyserver__caddy-6051', 'google__gson-2024', 'axios__axios-5316', 'fluent__fluentd-3641', 'jqlang__jq-2919', 'sharkdp__bat-1892', 'facebook__docusaurus-9183', 'preactjs__preact-4152', 'rubocop__rubocop-13653'}


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def fail(errors, message):
    errors.append(message)
    print(f'FAIL: {message}')


def main():
    errors = []
    if not TASKS_FILE.is_file() or not MANIFEST_FILE.is_file():
        print('FAIL: tasks.json or input_manifest.json missing')
        return 1
    try:
        data = json.loads(TASKS_FILE.read_text())
        manifest = json.loads(MANIFEST_FILE.read_text())
    except Exception as e:
        print(f'FAIL: invalid JSON: {type(e).__name__}')
        return 1
    tasks = data.get('tasks', [])
    ids = [x.get('instance_id') for x in tasks]
    if len(ids) != len(set(ids)):
        fail(errors, 'duplicate instance_id in tasks.json')
    if set(ids) != REQUIRED or data.get('task_order') != ids:
        fail(errors, 'task identities/order differ from the fixed ten-task set')
    conditions_path = PROJECT/'config/conditions.ten-task-v1.json'
    if conditions_path.is_file():
        c = json.loads(conditions_path.read_text())
        pairs = [(x['instance_id'],x['implementation_language']) for x in c['conditions']]
        expected = [(t['instance_id'],l) for t in tasks for l in t['candidate_languages']]
        if pairs != expected or len(set(pairs)) != 20 or any(len(t['candidate_languages'])!=2 or len(set(t['candidate_languages']))!=2 for t in tasks):
            fail(errors,'invalid, duplicate or noncandidate language condition')
        if c.get('tasks_file_sha256') != sha256(TASKS_FILE) or manifest.get('conditions_file_sha256') != sha256(conditions_path):
            fail(errors,'condition input hash mismatch')
    else:fail(errors,'fixed conditions file missing')
    if sum(t.get('domain')=='os_infrastructure' for t in tasks)!=6 or sum(t.get('domain')=='other' for t in tasks)!=4:
        fail(errors,'domain counts differ from 6/4')
    if manifest.get('tasks_file_sha256') != sha256(TASKS_FILE):
        fail(errors, 'tasks.json hash differs from input_manifest.json')
    for ref, spec in manifest.get('referenced_files', {}).items():
        p = Path(ref)
        if not p.is_file():
            fail(errors, f'referenced source file missing: {ref}')
        elif p.stat().st_size != spec.get('size_bytes') or sha256(p) != spec.get('sha256'):
            fail(errors, f'referenced source hash/size mismatch: {ref}')
    for task in tasks:
        iid = task.get('instance_id', '<missing>')
        case = Path(task.get('task_material_dir', ''))
        try:
            rec = json.loads((case / 'task_record.json').read_text())
            env = json.loads((case / 'environment.json').read_text())
            cm = json.loads((case / 'collection_manifest.json').read_text())
            if rec.get('instance_id') != iid or rec.get('repo') != task.get('repo'):
                fail(errors, f'{iid}: task identity/repository mismatch')
            if rec.get('base_commit') != task.get('base_commit') or env.get('head') != task.get('base_commit') or env.get('base_verification_status') != 'matched':
                fail(errors, f'{iid}: Base provenance mismatch')
            if rec.get('image') != task.get('image_ref') or env.get('image_ref') != task.get('image_ref') or env.get('image_id') != task.get('image_id'):
                fail(errors, f'{iid}: image reference or exact image ID mismatch')
            if cm.get('instance_id') != iid or cm.get('collection_status') != 'complete':
                fail(errors, f'{iid}: collection manifest identity/status invalid')
            for name in ('problem_statement.md', 'gold.patch', 'test.patch', 'eval_script.sh', 'task_record.json', 'environment.json', 'patch_files.json'):
                spec = cm.get('artifacts', {}).get(name)
                p = case / name
                if not spec or not p.is_file() or p.stat().st_size != spec.get('size_bytes') or sha256(p) != spec.get('sha256'):
                    fail(errors, f'{iid}: registered material hash invalid: {name}')
            readiness = task.get('sources', {}).get('readiness', {})
            ip = Path(readiness.get('inspection_result_path', ''))
            if not ip.is_file() or sha256(ip) != readiness.get('inspection_result_sha256'):
                fail(errors, f'{iid}: inspection result hash mismatch')
            else:
                inspection = json.loads(ip.read_text())
                if inspection.get('instance_id') != iid or inspection.get('base_commit') != task.get('base_commit') or inspection.get('image_id') != task.get('image_id') or inspection.get('state') != readiness.get('status'):
                    fail(errors, f'{iid}: inspection provenance mismatch')
        except Exception as e:
            fail(errors, f'{iid}: source record error ({type(e).__name__})')
    docker = shutil.which('docker')
    if not docker:
        fail(errors, 'Docker executable unavailable')
    else:
        access = subprocess.run([docker, 'info'], capture_output=True, text=True, timeout=30)
        if access.returncode:
            fail(errors, 'Docker daemon access unavailable')
        for task in tasks:
            iid = task.get('instance_id')
            image_id = task.get('image_id')
            inspected = subprocess.run([docker, 'image', 'inspect', image_id, '--format', '{{.Id}} {{json .RepoDigests}}'], capture_output=True, text=True, timeout=30)
            if inspected.returncode:
                fail(errors, f'{iid}: exact local image unavailable')
                continue
            fields = inspected.stdout.strip().split(' ', 1)
            if not fields or fields[0] != image_id:
                fail(errors, f'{iid}: local image ID differs')
            digest = task.get('image_digest', '')
            if digest and digest not in inspected.stdout:
                fail(errors, f'{iid}: registered image digest not present locally')
    py = subprocess.run([sys.executable, '--version'], capture_output=True, text=True)
    git = shutil.which('git')
    git_version = subprocess.run([git, '--version'], capture_output=True, text=True) if git else None
    disk = shutil.disk_usage(PROJECT)
    print(f'Python: {(py.stdout or py.stderr).strip()}')
    print(f'Git: {git_version.stdout.strip() if git_version else "unavailable"}')
    print(f'Disk free at project: {disk.free // (1024**3)} GiB')
    if errors:
        print(f'Input check failed: {len(errors)} issue(s)')
        return 1
    print('Input check passed: 10 tasks, 20 language conditions, source hashes, inspection records and exact local images verified.')
    print('No container was started; no image was pulled; no build, test or evaluation was run.')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
