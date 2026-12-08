"""Recompute published mechanical counts while keeping manual classifications explicit."""
import argparse,csv,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('csv',type=Path);a=p.parse_args();rows=list(csv.DictReader(a.csv.open()))
print(json.dumps({'runs':len(rows),'total_tokens':sum(int(r['total_tokens']) for r in rows),'official_passed':sum(r.get('official_status')=='passed' for r in rows),'manual_language_satisfied':sum(r.get('language_status')=='satisfied' for r in rows),'warning':'language_status is externally authored researcher judgment, not mechanically recomputed'},indent=2))
