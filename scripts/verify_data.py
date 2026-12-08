"""Validate private inputs without starting Docker or a model."""
import argparse
from workspace_runner import load_task
p=argparse.ArgumentParser();p.add_argument('--instance-id',action='append',required=True);a=p.parse_args()
for iid in a.instance_id:
    task,image=load_task(iid)
    print(iid, 'verified', image)
