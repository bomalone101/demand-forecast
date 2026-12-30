"""SEM and GB day-ahead prices with demand and wind forecasts, one row per half hour. Standard library only.
Run:  python prices.py      Writes site/power/data/halfhours.csv and status.json for the app at /power/.
Safe to run as often as you like: it only adds what is missing, and never removes a day.
SEM prices   SEMOpx: hourly reference price on the day, replaced by the half-hourly market result once SEMOpx files it (about a day and a half later)
GB prices    NESO data portal: N2EX hourly day-ahead price, NESO Open Data Licence
Rate         ECB euro reference rate
Forecasts    EirGrid Smart Grid Dashboard (island of Ireland); Elexon Insights (GB)
A trading day runs from 23:00 the evening before to 23:00, Irish time."""
import csv,datetime as dt,json,os,re,sys,time,urllib.parse,urllib.request
from zoneinfo import ZoneInfo
IE=ZoneInfo("Europe/Dublin"); U=dt.timezone.utc; H=dt.timedelta(minutes=30); DAY=dt.timedelta(1)
OUT=os.path.join(os.path.dirname(os.path.abspath(__file__)),"site","power","data")
COLS="day,seq,start,sem_price_eur,gbp_per_eur,gb_price_gbp,sem_demand_mw,gb_demand_mw,sem_wind_mw,gb_wind_mw,gb_basis,sem_basis".split(",")
NESO="4f27eea5-7038-4f73-9740-e3e4ad47c26a"; notes=[]

def get(u,js=True,tries=3):
    for i in range(tries):
        try:
            x=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"demand-forecast (github.com/bomalone101/demand-forecast)"}),timeout=60).read().decode("utf-8-sig")
            return json.loads(x) if js else x
        except urllib.error.HTTPError as e:
            if e.code==404: return None
            err=str(e)
        except Exception as e: err=str(e)
        print("retry",u[:90],err[:90],flush=True); time.sleep(31 if "neso" in u else 4*(i+1))
    return None

def slots(d):
    """The UTC start of each half hour of trading day d: 48, or 46 and 50 when the clocks change."""
    a=dt.datetime.combine(d-DAY,dt.time(23),IE).astimezone(U); b=dt.datetime.combine(d,dt.time(23),IE).astimezone(U); o=[]
    while a<b: o.append(a); a+=H
    return o
utc=lambda s:dt.datetime.fromisoformat(s.replace("Z","+00:00")).astimezone(U)
hour=lambda t:t.replace(minute=0)
number=lambda v,lo,hi:float(v) if v not in (None,"") and lo<=float(v)<=hi else None

def sem_hourly(d):
    """{UTC hour: EUR/MWh} from the SEMOpx hourly reference price."""
    x=get(f"https://reports.semopx.com/documents/DAM_60MinHarmonisedReferencePrice_{d:%Y%m%d}.xml",js=False)
    if not x: return {}
    for part in re.split(r"<BiddingAreaTimeSeries\b",x)[1:]:
        if '10YIE-1001A00010' in part:
            v=re.findall(r'<MarketPriceRoundedAmount v="([^"]+)"',part); t=re.search(r'<DocumentTimeInterval v="([^/"]+)/',x)
            s=slots(d)[::2]
            if t and utc(t[1])==s[0] and len(v)==len(s): return {a:number(b,-500,5000) for a,b in zip(s,v)}
            notes.append(f"SEM hourly file for {d} not in the expected layout")
    return {}

def sem_files():
    """{trading day: file name} of the half-hourly SEMOpx day-ahead results filed lately."""
    j=get("https://reports.semopx.com/api/v1/documents/static-reports?page_size=100&Group=Market%20Data&ResourceName=MarketResult_SEM-DA&sort_by=Date&order_by=DESC")
    o={}
    for i in (j or {}).get("items",[]):
        m=re.match(r"MarketResult_SEM-DA_PWR-MRC-D\+1_(\d{8})\d{6}_",i["ResourceName"])
        if m: o.setdefault(dt.datetime.strptime(m[1],"%Y%m%d").date()+DAY,i["ResourceName"])
    return o

def sem_half(name):
    """{UTC half hour: EUR/MWh} from one half-hourly result file."""
    x=get("https://reports.semopx.com/documents/"+urllib.parse.quote(name,safe="+"),js=False); L=(x or "").splitlines(); here=False
    for i,l in enumerate(L):
        if l.startswith("Market;"): here=l.strip()=="Market;ROI-DA"
        if here and l.startswith("Index prices;30;EUR"):
            t,v=(L[i+k].strip().strip(";").split(";") for k in (1,2))
            return {utc(a):number(b.replace(",","."),-500,5000) for a,b in zip(t,v)}
    return {}

def gb_hourly():
    """{UTC hour: GBP/MWh} for about the last 40 days, from NESO."""
    q=urllib.parse.urlencode({"resource_id":NESO,"limit":1000,"sort":"Date desc"})
    j=get("https://api.neso.energy/api/3/action/datastore_search?"+q); o={}
    for r in ((j or {}).get("result") or {}).get("records",[]):
        a=r["Delivery Period"].split("-")[0].strip(); p=number(r["Price"],-500,6000)
        if p is not None: o[gb_time(r["Date"][:10],a)]=p
    return o
def gb_time(d,a): return dt.datetime.fromisoformat(f"{d}T{a[:5]}").replace(tzinfo=U)

def rates():
    x=get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml",js=False) or ""
    return {dt.date.fromisoformat(d):float(m) for d,b in re.findall(r"time=['\"]([\d-]+)['\"]>(.*?)(?=<Cube time|$)",x,re.S) for m in re.findall(r"currency=['\"]GBP['\"] rate=['\"]([\d.]+)",b)}

def irish(d,kind,area):
    j=get(f"https://www.smartgriddashboard.com/api/chart/?region=ALL&chartType={kind}&dateRange=day&dateFrom={d-DAY:%d-%b-%Y}&dateTo={d:%d-%b-%Y}&areas={area}") or {}
    o={}
    for r in j.get("Rows") or []:
        t=dt.datetime.strptime(r["EffectiveTime"],"%d-%b-%Y %H:%M:%S").replace(tzinfo=IE).astimezone(U)
        if t.minute in (0,30): o[t]=number(r["Value"],0,15000)
    return o

def elexon(path,d,field,more=""):
    a,b=slots(d)[0],slots(d)[-1]+H; f="%Y-%m-%dT%H:%MZ"
    j=get(f"https://data.elexon.co.uk/bmrs/api/v1/{path}/latest?format=json&from={a.strftime(f)}&to={b.strftime(f)}{more}") or {}
    return {utc(r["startTime"]):number(r[field],0,90000) for r in j.get("data",[])}

def load():
    p=os.path.join(OUT,"halfhours.csv"); D={}
    if os.path.exists(p):
        for r in csv.DictReader(open(p,encoding="utf-8")): D.setdefault(dt.date.fromisoformat(r["day"]),[]).append(r)
    return D

def main():
    now=dt.datetime.now(IE); D=load(); before={d:[dict(r) for r in v] for d,v in D.items()}; today=now.date(); gb=gb_hourly(); fx=rates()
    if not gb: notes.append("NESO did not answer")
    txt=lambda v:"" if v is None else f"{v:g}" if v<1000 else str(round(v))
    for d in (today,today+DAY):                       # new days, once SEMOpx has published
        S=slots(d)
        if d not in D:
            sem=sem_hourly(d); rate=[fx[k] for k in sorted(fx) if k<d]
            if len(sem)*2!=len(S) or None in sem.values() or not rate: print("no SEM price yet for",d); continue
            D[d]=[dict(zip(COLS,[str(d),i,t.astimezone(IE).strftime("%H:%M"),txt(sem[hour(t)]),f"{rate[-1]:.5f}","","","","","","","hourly"])) for i,t in enumerate(S)]
        F4=("sem_demand_mw","gb_demand_mw","sem_wind_mw","gb_wind_mw")
        if d>today or any(r[c]=="" for r in D[d] for c in F4):    # once the day has come, only blanks are filled
            new=[("sem_demand_mw",irish(d,"demand","demandforecast"),lambda t:t),("sem_wind_mw",irish(d,"wind","windforecast"),lambda t:t),
                 ("gb_demand_mw",elexon("forecast/demand/day-ahead",d,"transmissionSystemDemand","&boundary=N"),lambda t:t),("gb_wind_mw",elexon("forecast/generation/wind",d,"generation"),hour)]
            for c,v,k in new:
                if not v: notes.append(f"no {c} for {d}")
                for r,t in zip(D[d],S):
                    if v.get(k(t)) is not None and (d>today or r[c]==""): r[c]=txt(v[k(t)])
    for d,rows in D.items():                          # GB price wherever it is missing
        S=slots(d)
        if any(r["gb_price_gbp"]=="" for r in rows) and all(hour(t) in gb for t in S):
            for r,t in zip(rows,S): r["gb_price_gbp"]=txt(gb[hour(t)]); r["gb_basis"]="hourly"
    want=[d for d in D if D[d][0]["sem_basis"]=="hourly" and d<today]
    files=sem_files() if want else {}
    for d in want:                                    # hourly SEM price to half-hourly
        v=sem_half(files[d]) if d in files else {}; S=slots(d)
        if all(v.get(t) is not None for t in S):
            pairs=[(v[S[i]]+v[S[i+1]])/2-float(D[d][i]["sem_price_eur"]) for i in range(0,len(S),2)]
            if max(map(abs,pairs))>1: notes.append(f"half-hourly SEM prices for {d} do not average to the hourly ones: kept hourly"); continue
            for r,t in zip(D[d],S): r["sem_price_eur"]=txt(v[t]); r["sem_basis"]="30min"
    for d in D:
        assert len(D[d])==len(slots(d)),f"{d}: wrong number of half hours"
    assert set(before)<=set(D)
    changed=D!=before; os.makedirs(OUT,exist_ok=True)
    if changed:
        with open(os.path.join(OUT,"halfhours.csv"),"w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,COLS,lineterminator="\n"); w.writeheader()
            for d in sorted(D): w.writerows(D[d])
        json.dump({"updated":now.strftime("%Y-%m-%dT%H:%M"),"notes":notes},open(os.path.join(OUT,"status.json"),"w"))
    last=max(D); print("OK" if changed else "NO CHANGE","latest day",last,"SEM",D[last][0]["sem_basis"],"GB",D[last][0]["gb_basis"] or "not out yet","notes:",notes or "none")
    if now.hour>=17 and (last<=today or not D[last][0]["gb_basis"]): sys.exit("STOP: tomorrow's prices are not complete")
if __name__=="__main__": main()
