"""Is a new PDF due?  python report_due.py: exit code 0 if yes.  python report_due.py make: makes site/power/report.pdf and report.json."""
import csv,hashlib,json,os,subprocess,sys
from prices import OUT
R=os.path.join(OUT,"report.json"); PDF=os.path.join(os.path.dirname(OUT),"report.pdf")
rows=lambda n:list(csv.DictReader(open(os.path.join(OUT,n),encoding="utf-8"))) if os.path.exists(os.path.join(OUT,n)) else []
P,F=rows("halfhours.csv"),rows("flows.csv"); full=[d for d in {r["day"] for r in P} if sum(r["day"]==d and r["gb_price_gbp"]!="" for r in P)==48]   # 48: no PDF on clock-change days
day=max(full); mine=[[r for r in x if r["day"]==day] for x in (P,F)]; mark=hashlib.sha256(json.dumps(mine).encode()).hexdigest()[:16]
old=json.load(open(R)) if os.path.exists(R) else {}
if len(sys.argv)<2: sys.exit(0 if old.get("mark")!=mark else 1)
f=os.path.join(OUT,"flows.csv")
if not os.path.exists(f): f="/tmp/flows.csv"; open(f,"w").write("day,seq\n")
subprocess.run([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),"report.py"),day,os.path.join(OUT,"halfhours.csv"),f,PDF],check=True)
json.dump({"day":day,"flows":len(mine[1])==48,"mark":mark},open(R,"w"))
