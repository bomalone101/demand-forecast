"""Ireland demand forecast, D+1..D+5, half-hourly. Run once each morning:  python forecast.py
Reads   history.npz (demand and archived weather forecasts up to a fixed date) and forecasts/ (earlier runs)
Fetches everything since then, retrains, and writes forecasts/<today>.csv and site/data/*.csv for the app.
Data: EirGrid system data and Smart Grid Dashboard (demand); Open-Meteo.com, CC BY 4.0 (weather).
Prototype. Not an input to system operation."""
import sys,os,json,time,datetime as dt,urllib.request,urllib.parse,numpy as np,pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor as GB
import eirgrid
T=dt.timedelta
def easter(y):
    a,b,c=y%19,y//100,y%100;d,e=divmod(b,4);f=(b+8)//25;g=(b-f+1)//3
    h=(19*a+b-d-g+15)%30;i,k=divmod(c,4);l=(32+2*e+2*i-h-k)%7;m=(a+11*h+22*l)//451
    mo,da=divmod(h+l-7*m+114,31);return dt.date(y,mo,da+1)

def holidays(y):
    """Irish public holidays, Good Friday and observed weekdays."""
    D=dt.date; first_mon=lambda m:D(y,m,1)+dt.timedelta((7-D(y,m,1).weekday())%7)
    lo=D(y,10,31); lo-=dt.timedelta(lo.weekday())
    s={D(y,1,1),D(y,3,17),D(y,12,25),D(y,12,26),easter(y)-dt.timedelta(2),easter(y)+dt.timedelta(1),
       first_mon(5),first_mon(6),first_mon(8),lo}
    if y>=2023: s.add(D(y,2,1) if D(y,2,1).weekday()==4 else first_mon(2))
    return s
HOL=set().union(*(holidays(y) for y in range(2019,2041)))
def aware(d):
    """Holiday -> most recent ordinary Sunday at least 2 days back; else same weekday, skipping holidays."""
    if d in HOL:
        r=d-dt.timedelta(2)
        while r.weekday()!=6: r-=dt.timedelta(1)
        # keep the reference no later than the day before a D+5 forecast is issued
        if (d-r).days<6: r-=dt.timedelta(7)
        return r
    r=d-dt.timedelta(7)
    while r in HOL: r-=dt.timedelta(7)
    return r

def fill(M):
    # clock-change hours and blanked faults: borrow same half-hour from a week earlier (inputs only)
    M=M.reindex([d.date() for d in pd.date_range(M.index[0],M.index[-1])])
    return M.fillna(M.shift(7)).fillna(M.shift(14))

def features(M,h,days):
    G=fill(M); gap=h+1; rows=[]; idx=[]
    hh=np.arange(48)
    for d in days:
        need=[d-T(gap+6),aware(d),d-T(28)]
        if any(n not in G.index for n in need): continue
        last7=G.loc[d-T(gap+6):d-T(gap)]
        if last7.isna().any().any(): continue
        level=last7.values.mean(); prof=last7.values.mean(axis=0)
        ref=G.loc[aware(d)].values; lastd=d-T(gap); lp=G.loc[lastd].values
        # how the latest known day compares with its own like-for-like day a week before
        rl=aware(lastd); drift=lp.mean()/G.loc[rl].mean() if rl in G.index else 1
        prev=G.loc[d-T(gap+13):d-T(gap+7)].values.mean()
        w14=G.loc[d-T(14)].values if d-T(14) in G.index else ref
        doy=d.timetuple().tm_yday/365.25*2*np.pi
        near=min([abs((d-x).days) for x in (dt.date(d.year,12,25),dt.date(d.year-1,12,25))]) 
        sgn=(d-dt.date(d.year if d.month>6 else d.year-1,12,25)).days
        cal=[d.weekday(),np.sin(doy),np.cos(doy),np.sin(2*doy),np.cos(2*doy),d in HOL,(d-T(1)) in HOL,(d+T(1)) in HOL,sgn if near<16 else -99,
             lastd.weekday(),lastd in HOL,sum((d-T(k)) in HOL for k in range(gap,gap+7)),drift,level/prev]
        off=pd.Timestamp(d.isoformat()+" 12:00",tz="Europe/Dublin").utcoffset().seconds/3600
        X=np.column_stack([hh,np.tile(cal+[off],(48,1)),prof/level,ref/level,lp/level,w14/level])
        rows.append(np.column_stack([X,np.full(48,level)])); idx.append(d)
    return np.stack(rows),idx

V=["temperature_2m","shortwave_radiation","cloud_cover","wind_speed_10m"]
def wmat(w,col):
    s=w[col].copy()
    if "radiation" in col: s.index=s.index-pd.Timedelta("30min")   # API gives mean of the preceding hour
    s=s.resample("30min").interpolate(limit=2)
    l=s.index.tz_localize("UTC").tz_convert("Europe/Dublin")
    m=s.groupby([l.date,l.hour*2+l.minute//30]).mean().unstack()
    return m.interpolate(axis=1,limit_direction="both",limit=3)    # skipped spring hour

def solar_slope(M,R1,asof,n=42):
    """MW change per W/m2, from recent week-on-week changes, using days up to asof."""
    a=[];b=[]
    for k in range(n):
        d=asof-T(k); r=aware(d)
        if d in M.index and r in M.index and d in R1.index and r in R1.index:
            a.append(R1.loc[d].values[20:34]-R1.loc[r].values[20:34]); b.append((M.loc[d].values[20:34]-M.loc[r].values[20:34])-np.nanmean(M.loc[d].values[4:10]-M.loc[r].values[4:10]))
    if len(a)<20: return np.nan
    a=np.concatenate(a);b=np.concatenate(b);ok=~np.isnan(a+b);a=a[ok];b=b[ok]
    return float((a*b).sum()/((a*a).sum()+1e5))

def build(M,w,h):
    days=[d for d in M.index if d>=dt.date(2024,2,20)]
    X,idx=features(M,h,days); G=fill(M); gap=h+1
    F={v:wmat(w,f"{v}_previous_day{gap}") for v in V}; O={v:wmat(w,f"{v}_previous_day1") for v in V}   # day-1 forecast stands in for observed past weather
    keep=[];out=[]
    for i,d in enumerate(idx):
        r=aware(d); asof=d-T(gap); need=[asof-T(k) for k in range(7)]+[r]
        if d not in F[V[0]].index or any(n not in O[V[0]].index for n in need): continue
        level=X[i][0,-1]; cols=[]; f={};
        for v in V:
            fv=F[v].loc[d].values; rv=O[v].loc[r].values; mv=O[v].loc[asof-T(6):asof].values.mean(axis=0)
            f[v]=(fv,rv,mv); cols+=[fv,fv-rv,fv-mv]
        t=f[V[0]]; cols+=[np.full(48,t[0].mean()),np.full(48,(t[0]-t[1]).mean()),np.full(48,(t[0]-t[2]).mean())]
        y=F[V[0]].loc[d-T(1)].values.mean() if d-T(1) in F[V[0]].index else np.nan
        cols.append(np.full(48,y))
        s=solar_slope(G,O["shortwave_radiation"],asof); g=f["shortwave_radiation"]
        cols+=[np.full(48,s/level*1000),s*(g[0]-g[1])/level,s*(g[0]-g[2])/level]
        out.append(np.column_stack([X[i][:,:-1]]+cols+[X[i][:,-1]])); keep.append(d)
    return np.stack(out),keep

def ubuild(M,w,k):
    """All years: weather columns are blank before the weather archive starts in 2024."""
    XW,iw=build(M,w,k); XN,inn=features(M,k,list(M.index)); s=set(iw)
    keep=[i for i,d in enumerate(inn) if d not in s]; A=XN[keep]
    A=np.concatenate([A[:,:,:-1],np.full((len(A),48,XW.shape[2]-XN.shape[2]),np.nan),A[:,:,-1:]],axis=2)
    X=np.concatenate([A,XW]); idx=[inn[i] for i in keep]+list(iw); o=np.argsort(np.array(idx)); return X[o],[idx[i] for i in o]
BLEND=.15   # share of EirGrid's forecast in the "Combined" line; set on 1 Oct to 28 Dec 2026
PARAMS=dict(max_iter=900,learning_rate=.03,max_leaf_nodes=15,min_samples_leaf=60,l2_regularization=1.)
P={"dublin":(53.35,-6.26,.45),"cork":(51.90,-8.47,.17),"limerick":(52.66,-8.62,.10),"galway":(53.27,-9.05,.09),"athlone":(53.42,-7.94,.09),"waterford":(52.26,-7.11,.10)}
COLS=[f"{v}_previous_day{n}" for v in V for n in range(1,7)]

def getj(u,ok,tries=6):
    for i in range(tries):
        try:
            x=json.load(urllib.request.urlopen(u,timeout=90))
            if ok(x): return x
        except Exception as e: print("retry",str(e)[:100])
        time.sleep(4*(i+1))
    return None

def recent(first,D,folder):
    """Actual demand from the dashboard since the history file, kept in demand_recent.csv; the last three days are read again."""
    p=os.path.join(folder,"demand_recent.csv"); old={}
    if os.path.exists(p):
        q=pd.read_csv(p,index_col=0); old={dt.date.fromisoformat(i):r.values.astype(float) for i,r in q.iterrows()}
    out={}; d=min(first,D-T(2))
    while d<=D:
        if d in old and d<D-T(2) and np.isfinite(old[d]).sum()>=46: out[d]=old[d]
        else:
            v=np.array([np.nan if x is None else x for x in eirgrid.dashboard(d,"demandactual")]); out[d]=old[d] if d in old and np.isfinite(old[d]).sum()>np.isfinite(v).sum() else v
        d+=T(1)
    pd.DataFrame({k:v for k,v in out.items() if k<D}).T.round(1).to_csv(p); return out

def wx(a,b):
    tot=0
    for la,lo,g in P.values():
        q=urllib.parse.urlencode(dict(latitude=la,longitude=lo,start_date=a,end_date=b,hourly=",".join(V+COLS)))
        x=getj("https://previous-runs-api.open-meteo.com/v1/forecast?"+q,lambda x:"hourly" in x)
        if x is None: raise SystemExit("STOP: weather forecast not available")
        d=pd.DataFrame(x["hourly"]).set_index("time").astype(float); d.index=pd.to_datetime(d.index); tot=tot+d*g; time.sleep(1)
    return tot

def main():
    here=os.path.dirname(os.path.abspath(__file__)); H=np.load(os.path.join(here,"history.npz")); fdir,out=os.path.join(here,"forecasts"),os.path.join(here,"site","data")
    for q in (fdir,out): os.makedirs(q,exist_ok=True)
    now=pd.Timestamp.now(tz="Europe/Dublin"); D=now.date()
    d0=dt.date(2020,1,1); m=H["demand"].astype(float); m[m<0]=np.nan
    M=pd.DataFrame(m,index=[d0+T(i) for i in range(len(m))]); last=M.index[-1]
    new=recent(last+T(1),D,here)
    if np.isfinite(new[D-T(1)]).sum()<46: raise SystemExit("STOP: yesterday's demand is not complete on the Smart Grid Dashboard")
    miss=[str(d) for d in new if d<D and np.isfinite(new[d]).sum()<40]
    A=pd.concat([M.loc[:min(new)-T(1)],pd.DataFrame(new).T]); A.columns=range(48)
    M=A.loc[:D-T(1)]
    h=H["weather"].astype(float); h[h==-9999]=np.nan; h/=H["scale"]
    w=pd.DataFrame(h,columns=COLS,index=pd.date_range("2024-01-01",periods=len(h),freq="h"))
    n=wx(last+T(1),D+T(6))
    if n[V].loc[str(D+T(1)):str(D+T(5))].isna().any().any(): raise SystemExit("STOP: weather forecast has gaps")
    w=pd.concat([w.loc[:str(last)],n]); rows=[]
    M2=M.reindex(list(M.index)+[D+T(j) for j in range(6)])
    for k in range(1,6):
        t=D+T(k); wf=w.copy(); z=wf.index>=pd.Timestamp(D)
        for v in V: wf.loc[z,f"{v}_previous_day{k+1}"]=wf.loc[z,v]        # newest forecast for the days ahead
        X,idx=ubuild(M2,wf[COLS],k); ix=np.array(idx); tr=ix<D; te=ix==t
        y=(M2.loc[idx].values/X[:,:,-1])[tr].ravel(); x=X[tr][:,:,:-1].reshape(-1,X.shape[2]-1); ok=~np.isnan(y)
        sw=0.5**(np.repeat([(D-q).days/365 for q in ix[tr]],48)/2)
        f=GB(loss="absolute_error",categorical_features=[1,10],random_state=0,max_features=.5,**PARAMS).fit(x[ok],y[ok],sample_weight=sw[ok]).predict(X[te][0][:,:-1])*X[te][0][:,-1]
        if not (f.min()>1500 and f.max()<8500 and .75<f.mean()/X[te][0][0,-1]<1.25): raise SystemExit(f"STOP: forecast for {t} looks wrong")
        b=H["bands"][k-1,int(4<=t.month<=9)]
        rows+=[(D,t,k,s,round(f[s]),round(f[s]*b[0,s]),round(f[s]*b[1,s])) for s in range(48)]
        print("D+%d"%k,t,"mean",round(f.mean()),"peak",round(f.max()),flush=True)
    C=["issued","target","ahead","slot","mw","low","high"]; F=pd.DataFrame(rows,columns=C); F.to_csv(os.path.join(fdir,f"{D}.csv"),index=False)
    old=[pd.read_csv(f"{fdir}/{q}") for q in sorted(os.listdir(fdir)) if q.endswith(".csv") and q<f"{D}.csv"]
    L=pd.concat(old+[F]); 
    for c in ("issued","target"): L[c]=pd.to_datetime(L[c].astype(str)).dt.date
    hm=lambda s:f"{s//2:02d}:{s%2*30:02d}"
    # page files
    eirgrid.collect(D); G=fill(M); tso={}
    for q in sorted(os.listdir(eirgrid.TSO)) if os.path.isdir(eirgrid.TSO) else []:
        i=dt.date.fromisoformat(q[:-4]); z=pd.read_csv(os.path.join(eirgrid.TSO,q))
        for t,g in z.groupby("target"):
            v=np.full(48,np.nan); v[g.slot]=g.mw; tso[(dt.date.fromisoformat(t),(dt.date.fromisoformat(t)-i).days)]=v
    blank=lambda x:"" if x is None or np.isnan(x) else round(x); none=np.full(48,np.nan)
    o=F.copy(); o.insert(0,"time",[f"{a}T{hm(s)}" for a,s in zip(o.target,o.slot)])
    o["eirgrid_mw"]=[blank(tso.get((t,k),none)[s]) for t,k,s in zip(o.target,o.ahead,o.slot)]
    o.drop(columns=["target","slot"]).to_csv(f"{out}/forecast.csv",index=False)
    one=L[L.ahead==1].set_index(["target","slot"]).mw; r=[]
    for d in [D-T(i) for i in range(7,0,-1)]:
        for s in range(48): r.append((f"{d}T{hm(s)}",blank(A.loc[d].iloc[s]),one.get((d,s),""),blank(tso.get((d,1),none)[s])))
    pd.DataFrame(r,columns=["time","actual_mw","mw","eirgrid_mw"]).to_csv(f"{out}/actuals.csv",index=False)
    sc=[]
    for (t,k),g in L[L.target<D].groupby(["target","ahead"]):
        a=A.loc[t].values.astype(float); f,lo,hi=(np.full(48,np.nan) for _ in range(3)); f[g.slot]=g.mw; lo[g.slot]=g.low; hi[g.slot]=g.high
        e=tso.get((t,k),none); q=np.isfinite(a)&np.isfinite(f); both=q&np.isfinite(e); has=both.sum()>=40
        if has: q=both                                   # score both on the same half-hours
        elif q.sum()<46: continue
        b=G.loc[aware(t)].values; pct=lambda x:round(np.mean(abs(x-a)[q]/a[q])*100,2)
        sc.append((t,k,pct(f),pct(e) if has else "",pct((1-BLEND)*f+BLEND*e) if has else "",pct(b),round(f[q].max()-a[q].max()),round(e[q].max()-a[q].max()) if has else "",round(np.mean((a>=lo)[q]&(a<=hi)[q])*100)))
    pd.DataFrame(sc,columns=["day","ahead","error_pct","eirgrid_pct","combined_pct","last_week_pct","peak_miss_mw","eirgrid_peak_miss_mw","inside_range_pct"]).to_csv(f"{out}/scores.csv",index=False)
    try: eirgrid.today()
    except (SystemExit,Exception) as e: print("today's actuals not updated:",e)
    json.dump({"issued":str(D),"made_at":now.strftime("%Y-%m-%dT%H:%M"),"live_from":"2026-12-29","blend":BLEND},open(f"{out}/status.json","w"))
    print("OK",D,"history to",last,"days with gaps:",miss or "none","scored rows",len(sc))
if __name__=="__main__": main()
