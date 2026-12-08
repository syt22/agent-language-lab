"""Materialize exact external task inputs from an operator-supplied dataset archive."""
import argparse, hashlib, json
from pathlib import Path
import pyarrow.parquet as pq
from lab_paths import ROOT
p=argparse.ArgumentParser();p.add_argument('--dataset',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--instance-id',action='append');a=p.parse_args()
known=json.loads((ROOT/'tasks/dataset_manifest.json').read_text())
# Both raw acquisition and processed archive are historically recorded; never accept a new archive implicitly.
accepted={known['source_sha256'],'e6702d093d848d7bb0fef78c1bb880ce3168dd0b33e42ad2476df554278be917'}
if hashlib.sha256(a.dataset.read_bytes()).hexdigest() not in accepted:raise ValueError('dataset checksum not in fixed historical acquisition manifest')
tasks=json.loads((ROOT/'config/tasks.json').read_text())['tasks']; selected=set(a.instance_id or [t['instance_id'] for t in tasks]);rows={r['instance_id']:r for r in pq.read_table(a.dataset).to_pylist() if r['instance_id'] in selected}
for t in tasks:
    if t['instance_id'] not in selected:continue
    row=rows[t['instance_id']];blobs={'problem_statement.md':row['problem_statement'],'gold.patch':row['patch'],'test.patch':row['test_patch'],'eval_script.sh':row['eval_script']}
    # Exact task_record serialization is not derivable from parquet alone. Require the fixed external record.
    for source in t['sources'].values():
        name=Path(source['path']).name
        if name not in blobs:continue
        blob=blobs[name].encode()
        if hashlib.sha256(blob).hexdigest()!=source['sha256']:raise ValueError('material checksum mismatch: '+t['instance_id']+'/'+name)
    dest=a.output/t['instance_id'];dest.mkdir(parents=True,exist_ok=False)
    for name,value in blobs.items():
        (dest/name).write_text(value)
        for source in t['sources'].values():
            if source.get('path') and Path(source['path']).name==name:
                q=a.output/source['path'];q.parent.mkdir(parents=True,exist_ok=True);q.write_text(value)
print('Extracted verified text/patches. Supply hash-matching task_record.json from the fixed collection record, then run verify_data.py; no fallback is permitted.')
