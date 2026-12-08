#!/usr/bin/env python3
"""One lightweight source export/replay check, no repository tests."""
import importlib.util,json,hashlib,shutil,tempfile
from pathlib import Path
from workspace_runner import ROOT,load_task,run_path,create,export_patch,git,dx,call,write,test_path,overall,evaluate

def main():
    run=run_path(ROOT/'runs/step3-export-check-20261201');t,image=load_task('caddyserver__caddy-6051');cid=replay=None
    try:
        cid=create(t,image,run,'workspace');basefiles=git(cid,t,'ls-files').stdout.decode().splitlines()
        modify='README.md';delete='CONTRIBUTING.md'
        if delete not in basefiles:delete=next(p for p in basefiles if p.endswith('.md') and p!=modify)
        test='caddyconfig/caddyfile/lexer_test.go'
        def filebytes(p):return dx(cid,'cat','/testbed/'+p).stdout
        original_test=filebytes(test)
        # Tracked modification + executable mode, new directory/file, deletion,
        # existing test edit, and an artifact proven ignored by the existing repo.
        dx(cid,'bash','-c','cd /testbed && printf "\\nStep3 export fixture\\n" >> README.md && chmod +x README.md && mkdir -p pilot_export && printf "package pilot_export\\n" > pilot_export/new.go && printf "\\n// development-only change\\n" >> caddyconfig/caddyfile/lexer_test.go')
        dx(cid,'rm','/testbed/'+delete)
        ignore=None
        for candidate in ('pilot.o','pilot.test','.DS_Store','vendor/pilot.o'):
            if git(cid,t,'check-ignore','-q',candidate,check=False).returncode==0:ignore=candidate;break
        if not ignore:raise RuntimeError('no existing ignored artifact fixture path; do not edit ignore policy')
        dx(cid,'bash','-c','mkdir -p "$(dirname "$1")"; printf "artifact" > "$1"','bash','/testbed/'+ignore)
        expected=filebytes(modify);expected_new=filebytes('pilot_export/new.go')
        patch=export_patch(cid,t,image,run)
        excluded=json.loads((patch.parent/'excluded.json').read_text());assert test in excluded['test_paths'] and ignore in excluded['ignored_untracked_paths']
        assert filebytes(modify)==expected and filebytes('pilot_export/new.go')==expected_new
        replay=create(t,image,run,'replay')
        call(['docker','cp',str(patch),replay+':/tmp/replay.patch']);git(replay,t,'apply','--check','/tmp/replay.patch');git(replay,t,'apply','/tmp/replay.patch')
        assert dx(replay,'cat','/testbed/'+modify).stdout==expected
        assert dx(replay,'cat','/testbed/pilot_export/new.go').stdout==expected_new
        assert dx(replay,'test','!','-e','/testbed/'+delete,check=False).returncode==0
        assert dx(replay,'test','!','-e','/testbed/'+ignore,check=False).returncode==0
        assert dx(replay,'cat','/testbed/'+test).stdout==original_test
        assert dx(replay,'test','-x','/testbed/README.md',check=False).returncode==0
        assert test_path('gson/src/test/java/a.java') and test_path('lexer_test.go') and not test_path('src/new.go')
        assert overall({'FAIL_TO_PASS':{'a':'not_run'},'PASS_TO_PASS':{}},'tests_not_observed',0)=='incomplete_tests'
        assert overall({'FAIL_TO_PASS':{'a':'not_run'}},'target_related_compilation_failure',1)=='build_failed_target_missing'
        bad=run/'invalid.patch';bad.write_text('this is not a patch\n')
        invalid=evaluate(t,image,run_path(run/'invalid-patch'),bad);assert invalid['status']=='patch_failed' and invalid['tests']['FAIL_TO_PASS']['TestLexer']=='not_run'
        write(run/'check_result.json',{'passed':True,'modified':modify,'new_source':'pilot_export/new.go','deleted':delete,'ignored_artifact':ignore,'excluded_test':test,'executable_mode_preserved':True,'candidate_sha256':hashlib.sha256(patch.read_bytes()).hexdigest(),'invalid_patch_status':invalid['status'],'tests_not_run_not_passed':True})
        print('export/replay and critical fixtures passed')
    finally:
        for c in (cid,replay):
            if c:call(['docker','rm','-f',c],check=False)
if __name__=='__main__':main()
