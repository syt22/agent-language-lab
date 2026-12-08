"""Copy only checksum-verified files from an authorized historical material archive."""
import argparse,hashlib,json,shutil
from pathlib import Path
from lab_paths import ROOT
p=argparse.ArgumentParser();p.add_argument('--archive-root',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
index=json.loads((ROOT/'tasks/private-material-index.json').read_text());tasks=json.loads((ROOT/'config/tasks.json').read_text())['tasks']
if a.output.exists():raise FileExistsError('output exists; refusing overwrite')
checked=[]
for x in index:
    suffix=x['source_path'].removeprefix('archive://research-source/')
    src=a.archive_root/suffix
    if not src.is_file() or hashlib.sha256(src.read_bytes()).hexdigest()!=x['sha256']:raise ValueError('missing/hash mismatch: '+str(src))
    checked.append((src,a.output/x['relative_path']))
for src,dest in checked:dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
for t in tasks:
    for key,name in [('test_lists','task_record.json'),('test_patch','test.patch'),('evaluation_script','eval_script.sh'),('gold_patch','gold.patch')]:
        src=a.output/t['sources'][key]['path'];dst=a.output/t['instance_id']/name;dst.parent.mkdir(exist_ok=True);shutil.copyfile(src,dst)
print('Imported verified private files; none are added to Git')
