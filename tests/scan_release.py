"""Local content review. Print locations/categories only, never matched values."""
import json,re,subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1];issues=[];count=0;largest=[]
files=subprocess.check_output(['git','ls-files','--cached','-z'],cwd=root).decode().split('\0')
for name in filter(None,files):
 p=root/name;count+=1
 if p.is_symlink():issues.append({'path':name,'kind':'symbolic link not allowed'});continue
 if p.stat().st_size>2_000_000:issues.append({'path':name,'kind':'large file >2MB'})
 largest.append((p.stat().st_size,name))
 try:s=p.read_text()
 except UnicodeDecodeError:issues.append({'path':name,'kind':'non-text release file'});continue
 patterns=[('private-key',r'-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----'),('credential-token',r'(?<![A-Za-z0-9])sk-[A-Za-z0-9]{24,}'),('credential-assignment',r'(?im)^\s*(?:api_key|access_token|secret_key)\s*[:=]\s*[\"\x27][A-Za-z0-9_/-]{20,}')]
 for kind,pat in patterns:
  for m in re.finditer(pat,s):issues.append({'path':name,'line':s[:m.start()].count('\n')+1,'kind':kind})
 if name.startswith(('scripts/','tools/')) and p.suffix in ['.py','.yaml'] and re.search(r'/data2/shiyutang|/home/shiyutang|file:///tmp',s):issues.append({'path':name,'kind':'hidden machine path in active source'})
result={'files_scanned':count,'issues':issues,'largest':sorted(largest,reverse=True)[:8],'scope':'tracked file content; no secret matched values printed'}
print(json.dumps(result,indent=2));raise SystemExit(bool(issues))
