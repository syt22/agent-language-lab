"""Core no-network/no-Docker acceptance, safe for CI and clean checkouts."""
import ast,csv,json,os,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
os.environ['MSWEA_GLOBAL_CONFIG_DIR']=str(ROOT/'validation/local/empty-global')
def run(*args):subprocess.run([sys.executable,*args],check=True,cwd=ROOT)
with tempfile.TemporaryDirectory(prefix='language-lab-fixtures-') as td:
    run('scripts/run_agent.py','--help')
    run('scripts/check_text_action_fences.py')
    run('scripts/check_runtime_policy_fixtures.py')
    run('scripts/check_design_state_fixtures.py',str(Path(td)/'B'))
    run('scripts/check_self_analysis_c_fixtures.py',str(Path(td)/'C'))
    os.environ['LAB_FIXTURE_OUTPUT']=str(Path(td)/'entry')
    Path(os.environ['LAB_FIXTURE_OUTPUT']).mkdir()
    run('tests/check_entry.py')
    os.environ['LAB_FIXTURE_OUTPUT']=str(Path(td)/'export')
    Path(os.environ['LAB_FIXTURE_OUTPUT']).mkdir()
    run('tests/check_export.py')
# No hidden executable source paths; all shipping source must parse.
for p in (ROOT/'scripts').glob('*.py'):ast.parse(p.read_text())
for module in ['swe_feature_screening','swe_task_materials','swe_multilang_feasibility']:
    run('-m',module,'--help')
rows=list(csv.DictReader((ROOT/'experiments/four-task-ac-unlimited-20261208-v1/results.csv').open()))
assert len(rows)==32 and len({r['condition'] for r in rows})==32
assert sum(int(r['total_tokens']) for r in rows)==23704628
assert all(int(r['input_tokens'])+int(r['output_tokens'])==int(r['total_tokens']) for r in rows)
print('PASS portable core: models=0 Docker=0; A/B/C, snapshots, exceptions, export negatives, 32 result identities')
