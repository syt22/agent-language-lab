"""Karma reporter paths plus the pinned official parser's legacy suite identifiers."""
import re,json
from pathlib import Path

def karma_results(log):
    clean=re.sub(r'\x1b\[[0-9;]*m','',log)
    started=False;stack=[];legacy=[];legacy_indent=-1;rows=[]
    # Reproduce the official parser's suite state, including equal-indent siblings
    # retaining the previous suite. Keep actual reporter paths independently.
    for number,line in enumerate(clean.splitlines(),1):
        if line.startswith('SUMMARY:'):break
        if 'Starting browser' in line:started=True;continue
        if not started:continue
        m=re.match(r'^(\s*)?([✔✖])?\s(.*)$',line)
        if not m:continue
        indent,sign,name=m.groups()
        if indent and not sign:
            depth=len(indent)
            stack=[(d,n) for d,n in stack if d<depth]+[(depth,name)]
            if depth>legacy_indent:legacy_indent=depth;legacy.append(name)
            elif depth<legacy_indent:
                legacy_indent=depth
                if legacy:legacy.pop()
                continue
        if sign in ('✔','✖'):
            depth=len(indent or '')
            actual=' > '.join([n for d,n in stack if d<depth]+[name])
            rows.append({'official_id':' > '.join(legacy+[name]),'actual_path':actual,'status':'passed' if sign=='✔' else 'failed','line':number})
    return rows

def resolve_karma(log,record):
    rows=karma_results(log);found={};details={}
    aliases=json.loads((Path(__file__).resolve().parents[1]/'config/preact_test_identifiers.json').read_text())
    mapping=aliases['mapping']
    for group in ('FAIL_TO_PASS','PASS_TO_PASS'):
        for name in record[group]:
            matches=[r for r in rows if r['official_id']==name and r['actual_path']==mapping.get(name)]
            unexpected=[r for r in rows if r['official_id']==name and r['actual_path']!=mapping.get(name) and r['actual_path'] not in aliases['extra_actual_paths']]
            if unexpected:matches=matches+unexpected
            if len(matches)==1:
                found[name]=matches[0]['status'];details[name]={'match_state':'matched',**matches[0]}
            elif len(matches)>1:
                found[name]='unknown';details[name]={'match_state':'ambiguous','observations':matches}
            else:
                # No observed reporter line is not proof the test never ran.
                found[name]='unknown';details[name]={'match_state':'unmatched','execution_state':'unknown'}
    return found,{'listed_tests':details,'observations':rows,'extra_tests':[r for r in rows if r['official_id'] not in details or r['actual_path'] in aliases['extra_actual_paths']],'unmatched_is_not_confirmed_not_run':True}
