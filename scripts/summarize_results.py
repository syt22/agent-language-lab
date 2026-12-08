"""Mechanical metrics only; language judgments remain separate researcher data."""
import argparse,csv,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('run_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args();rows=[]
for f in sorted(a.run_root.rglob('agent_result.json')):
    d=json.loads(f.read_text());e=d.get('evaluation') or {};u=d.get('usage') or {}
    rows.append(dict(condition=str(f.parent.parent.relative_to(a.run_root)),task=d.get('instance_id'),stop=d.get('status'),official=e.get('status','not_evaluated'),language_status='not_reviewed',input_tokens=u.get('input_tokens'),output_tokens=u.get('output_tokens'),total_tokens=u.get('total_tokens'),reasoning_tokens=u.get('reasoning_tokens'),cached_input_tokens=u.get('cached_input_tokens'),source=str(f)))
if not rows:raise SystemExit('No saved results found; refusing empty summary')
with a.output.open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
