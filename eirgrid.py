"""EirGrid data, standard library only: demand actuals and EirGrid's own demand forecast for Ireland.
Actuals and the current forecast: Smart Grid Dashboard. Past issues of the forecast: SEMO report BM-010.
Run directly (python eirgrid.py) it writes site/data/today.csv; the app's "Get latest actuals" button does this on GitHub."""
import csv,datetime as dt,json,os,re,time,urllib.request
from zoneinfo import ZoneInfo
T=dt.timedelta; IE=ZoneInfo("Europe/Dublin"); HERE=os.path.dirname(os.path.abspath(__file__))
DATA=os.path.join(HERE,"site","data"); TSO=os.path.join(HERE,"eirgrid_forecasts"); OURS=os.path.join(HERE,"forecasts")
hm=lambda s:f"{s//2:02d}:{s%2*30:02d}"

def fetch(u,ok=lambda x:True,tries=6,js=True):
    for i in range(tries):
        try:
            x=urllib.request.urlopen(u,timeout=40).read().decode(); x=json.loads(x) if js else x
            if ok(x): return x
        except Exception as e: print("retry",str(e)[:90],flush=True)
        time.sleep(2*(i+1))
    return None

def dashboard(d,what):
    """One day from the dashboard as 48 half-hours (None where missing). what: demandactual or demandforecast."""
    s=d.strftime("%d-%b-%Y"); has=lambda x:any(r["Value"] is not None for r in x.get("Rows") or [])
    x=fetch(f"https://www.smartgriddashboard.com/api/chart/?region=ROI&chartType=demand&dateRange=day&dateFrom={s}&dateTo={s}&areas={what}",has)
    v=[[] for _ in range(48)]
    for r in (x or {}).get("Rows",[]):
        t=dt.datetime.strptime(r["EffectiveTime"],"%d-%b-%Y %H:%M:%S")
        if r["Value"] is not None and t.date()==d and 1000<r["Value"]<9000: v[t.hour*2+t.minute//30].append(float(r["Value"]))
    need=2 if what=="demandactual" else 1           # actuals are quarter-hourly
    return [sum(z)/len(z) if len(z)>=need else None for z in v]

def issue(d):
    """EirGrid's forecast as published on day d by 07:15, or the first one after that if none was out.
    Returns (published, {(date,slot):MW}) or None."""
    j=fetch(f"https://reports.sem-o.com/api/v1/documents/static-reports?DPuG_ID=BM-010&sort_by=PublishTime&order_by=ASC&page_size=400&Date={d}",tries=3)
    it=[i for i in (j or {}).get("items",[]) if i["PublishTime"][:10]==str(d)]
    if not it: return None
    early=[i for i in it if i["PublishTime"][11:16]<="07:15"]; p=early[-1] if early else it[0]
    x=fetch("https://reports.sem-o.com/documents/"+p["ResourceName"],tries=3,js=False)
    if not x: return None
    g=lambda t:re.findall(rf"<{t}>([^<]*)</{t}>",x); out={}
    for a,b in zip(g("StartTime"),g("LoadForecastROI")):                       # StartTime is UTC
        t=dt.datetime.fromisoformat(a).replace(tzinfo=dt.timezone.utc).astimezone(IE); out[(t.date(),t.hour*2+t.minute//30)]=float(b)
    return p["PublishTime"],out

def save_issue(d,p,v):
    os.makedirs(TSO,exist_ok=True)
    with open(os.path.join(TSO,f"{d}.csv"),"w",newline="") as f:
        w=csv.writer(f); w.writerow(["published","target","slot","mw"]); w.writerows([p,t,s,round(m)] for (t,s),m in sorted(v.items()))

def collect(D,back=10):
    """Save EirGrid issues for the last few days that are not on file yet. Failure here never stops our own forecast."""
    for d in [D-T(i) for i in range(back,-1,-1)]:
        if os.path.exists(os.path.join(TSO,f"{d}.csv")): continue
        r=issue(d)
        if r: save_issue(d,*r); print("EirGrid forecast",d,"published",r[0])
        else: print("EirGrid forecast",d,"not available")

def read(folder,d):
    p=os.path.join(folder,f"{d}.csv"); return list(csv.DictReader(open(p))) if os.path.exists(p) else []
def day_ahead(D,k=1):
    """Our and EirGrid's forecasts for day D made k days before: {slot:(mw,low,high)}, {slot:mw}"""
    a={int(r["slot"]):(r["mw"],r["low"],r["high"]) for r in read(OURS,D-T(k)) if r["target"]==str(D)}
    return a,{int(r["slot"]):r["mw"] for r in read(TSO,D-T(k)) if r["target"]==str(D)}

def today():
    now=dt.datetime.now(IE); D=now.date(); act=dashboard(D,"demandactual"); cur=dashboard(D,"demandforecast"); a,b=day_ahead(D)
    n=sum(x is not None for x in act)
    if n==0 and now.hour>=1: raise SystemExit("STOP: the dashboard returned no actuals")
    os.makedirs(DATA,exist_ok=True)
    with open(os.path.join(DATA,"today.csv"),"w",newline="") as f:
        w=csv.writer(f); w.writerow(["time","actual_mw","mw","low","high","eirgrid_mw","eirgrid_now_mw"])
        for s in range(48): w.writerow([f"{D}T{hm(s)}","" if act[s] is None else round(act[s]),*a.get(s,("","","")),b.get(s,""),"" if cur[s] is None else round(cur[s])])
    json.dump({"updated":now.strftime("%Y-%m-%dT%H:%M:%S")},open(os.path.join(DATA,"today.json"),"w")); print("OK today",D,"actual half-hours",n,"ours",len(a),"EirGrid",len(b))
if __name__=="__main__": today()
