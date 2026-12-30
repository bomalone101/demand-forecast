"""Interconnector data for the power app: Moyle, EWIC and Greenlink. Standard library only.
Run:  python flows.py       Adds what is missing to site/power/data/: ntc.csv, flows.csv, metered.csv, flows_status.json
Safe to run as often as you like: a stored half hour is never changed or removed.
ntc.csv      SEMOpx Intraday Auction 1 net transfer capacities, out at about 15:30 for tomorrow
flows.csv    SEMOpx Intraday Auction 1 scheduled flows with those limits, out at about 18:00 for tomorrow
metered.csv  Elexon metered flows. Positive is into Ireland or Northern Ireland (Elexon's own sign is the opposite)."""
import csv,datetime as dt,json,os,re,sys,urllib.parse
from prices import DAY,H,IE,OUT,get,slots,utc
FIRST=dt.date(2026,12,1)
WAY={"GB-NI":"moyle_gb_to_ni","NI-GB":"moyle_ni_to_gb","GB-IE":"ewic_gb_to_ie","IE-GB":"ewic_ie_to_gb","GB2-IE2":"greenlink_gb_to_ie","IE2-GB2":"greenlink_ie_to_gb"}
WAYS=["moyle_gb_to_ni","moyle_ni_to_gb","ewic_ie_to_gb","ewic_gb_to_ie","greenlink_ie_to_gb","greenlink_gb_to_ie"]
KEY=["day","seq","start"]; HEAD={"ntc":KEY+WAYS,"flows":KEY+WAYS+["cap_"+w for w in WAYS],"metered":KEY+["moyle_mw","ewic_mw","greenlink_mw"]}
LINKS={"moyle_mw":"Northern Ireland(Moyle)","ewic_mw":"Ireland(East-West)","greenlink_mw":"Ireland (Greenlink)"}
notes=[]; txt=lambda v:f"{v:g}"

def load(n):
    p=os.path.join(OUT,n+".csv")
    if not os.path.exists(p): return {}
    return {(dt.date.fromisoformat(r["day"]),int(r["seq"])):r for r in csv.DictReader(open(p,encoding="utf-8"))}
def save(n,D):
    with open(os.path.join(OUT,n+".csv"),"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,HEAD[n],lineterminator="\n"); w.writeheader(); w.writerows(D[k] for k in sorted(D))
def row(d,i,t,v): return {"day":str(d),"seq":i,"start":t.astimezone(IE).strftime("%H:%M"),**{k:txt(x) for k,x in v.items()}}

def semo(kind,tag,d):
    """{way: [MW for each half hour of d]} from a SEMOpx IDA1 file, or None if it is not out or not as expected."""
    x=get(f"https://reports.semopx.com/documents/IDA1_{kind}_{d:%Y%m%d}.xml",js=False)
    if not x: return None
    S=slots(d); o={}; a=re.search(r'<(?:Applicable|Document)?TimeInterval v="([^/"]+)/',x)
    for part in re.split(r"(?=<InterconnectorDirection )",x)[1:]:
        w=WAY.get(re.match(r'<InterconnectorDirection v="([^"]+)"',part)[1])
        v=[(re.search(r'<StartTime v="[^"]*?(\d\d:\d\d)(?::\d\d)?Z?"',i),re.search(rf'<{tag} v="([^"]+)"',i)) for i in re.findall(r"<Interval>.*?</Interval>",part,re.S)]
        if w and len(v)==len(S) and all(s and n and s[1]==t.strftime("%H:%M") for (s,n),t in zip(v,S)): o[w]=[float(n[1]) for _,n in v]
    if len(o)!=6 or not a or utc(a[1])!=S[0] or any(not 0<=n<=600 for v in o.values() for n in v):
        notes.append(f"{kind} for {d} not in the expected layout"); return None
    return o

def main():
    now=dt.datetime.now(IE); today=now.date(); ntc,flows,met=load("ntc"),load("flows"),load("metered"); n0=(len(ntc),len(flows),len(met)); os.makedirs(OUT,exist_ok=True)
    days=[FIRST+DAY*i for i in range((today+DAY-FIRST).days+1)]
    for d in days:
        S=slots(d)
        if (d,0) not in ntc:
            c=semo("InterconnectorCapacitiesNTC","NTC",d)
            if c:
                for i,t in enumerate(S): ntc[d,i]=row(d,i,t,{w:c[w][i] for w in WAYS})
        if (d,0) not in flows and (d,0) in ntc:
            f=semo("InterconnectorFlows","TotalScheduled",d)
            if f:
                cap={w:[float(ntc[d,i][w]) for i in range(len(S))] for w in WAYS}
                if any(f[w][i]>cap[w][i]+1 for w in WAYS for i in range(len(S))): notes.append(f"scheduled flow for {d} is above its limit: left out")
                elif any(f[a][i]>0 and f[b][i]>0 for a,b in zip(WAYS[::2],WAYS[1::2]) for i in range(len(S))): notes.append(f"scheduled flow for {d} runs both ways on a link: left out")
                else:
                    for i,t in enumerate(S): flows[d,i]=row(d,i,t,{**{w:f[w][i] for w in WAYS},**{"cap_"+w:cap[w][i] for w in WAYS}})
    due=lambda t:t+H+dt.timedelta(minutes=10)<=now
    miss=[(d,i,t) for d in days for i,t in enumerate(slots(d)) if due(t) and (d,i) not in met]
    while miss:                                        # Elexon, a week at a time
        a=miss[0][0]; part=[m for m in miss if m[0]<a+DAY*7]; miss=miss[len(part):]; got={}
        for k,name in LINKS.items():
            q=urllib.parse.urlencode({"settlementDateFrom":a-DAY,"settlementDateTo":min(part[-1][0],today),"interconnectorName":name,"format":"json"},quote_via=urllib.parse.quote)
            j=get("https://data.elexon.co.uk/bmrs/api/v1/generation/outturn/interconnectors?"+q) or {}
            got[k]={utc(r["startTime"]):0-r["generation"] for r in j.get("data",[]) if r.get("generation") is not None}
            if not got[k]: notes.append(f"no metered data for {name} from {a}")
        for d,i,t in part:
            v={k:got[k].get(t) for k in LINKS}
            if all(x is not None and abs(x)<=600 for x in v.values()): met[d,i]=row(d,i,t,v)
    for d in {k[0] for k in met}&{k[0] for k in flows}:   # do the metered and scheduled signs agree?
        s=[]
        for i in range(len(slots(d))):
            if (d,i) in met and (d,i) in flows:
                m=sum(float(met[d,i][k]) for k in LINKS); f=sum(float(flows[d,i][w])*(1 if w in ("moyle_gb_to_ni","ewic_gb_to_ie","greenlink_gb_to_ie") else -1) for w in WAYS)
                if abs(m)>200 and abs(f)>200: s.append(m*f>0)
        if len(s)>=10 and sum(s)<len(s)/2: sys.exit(f"STOP: metered and scheduled flows run opposite ways on {d}; nothing saved")
    changed=(len(ntc),len(flows),len(met))!=n0
    if changed:
        save("ntc",ntc); save("flows",flows); save("metered",met)
        json.dump({"updated":now.strftime("%Y-%m-%dT%H:%M"),"notes":notes},open(os.path.join(OUT,"flows_status.json"),"w"))
    last=lambda D:"%s %s"%max(D) if D else "none"
    print("OK" if changed else "NO CHANGE",f"NTC to {last(ntc)}, flows to {last(flows)}, metered to {last(met)}, rows {len(ntc)} {len(flows)} {len(met)}, notes:",notes or "none")
    if (now.hour,now.minute)>=(18,45) and (today+DAY,0) not in flows: sys.exit("STOP: tomorrow's scheduled flows are not in")
if __name__=="__main__": main()
