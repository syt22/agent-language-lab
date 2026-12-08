import csv,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
a=json.loads((ROOT/'config/tasks.json').read_text())
assert len(a['tasks'])==10 and len({t['instance_id'] for t in a['tasks']})==10
b=json.loads((ROOT/'tasks/four-task-v1.json').read_text());assert len(b['tasks'])==4
r=list(csv.DictReader((ROOT/'experiments/four-task-ac-unlimited-20261208-v1/results.csv').open()))
assert len(r)==32 and sum(int(x['total_tokens']) for x in r)==23704628
for p in (ROOT/'config').glob('*.json'):json.loads(p.read_text())
print('PASS public metadata and published 32-run table')
