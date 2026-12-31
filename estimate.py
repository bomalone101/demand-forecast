"""Trial estimate of tomorrow's SEM day-ahead prices, made before the auction result. Needs numpy and pandas.
Run:  python estimate.py [folder of github.com/Nabel7/isem-live-forecasts]     Adds one day to site/power/data/estimates.json
      python estimate.py --test [folder]    Works out tomorrow's again and prints it, saving nothing
It waits for NESO to publish the GB price, and saves nothing once SEMOpx has published SEM: an estimate made late does not count.
v1: ridge regression on the GB price and on demand left after wind. v2: mean of v1 and a nearest-hours method.
v3 (from 28 Dec 2026): v2, but a SEM premium over GB is trimmed when little SEM demand is left after wind."""
import datetime as dt,json,os,sys,time
import numpy as np,pandas as pd
import prices as P
TEST="--test" in sys.argv; ext=next((a for a in sys.argv[1:] if not a.startswith("--")),""); FILE=os.path.join(P.OUT,"estimates.json")
now=lambda:dt.datetime.now(P.IE)

def v1(tr,te):
    c=['gb','sr','gr','sr2'];X=tr[c].values;m,s=X.mean(0),X.std(0)+1e-9;Z=np.c_[np.ones(len(X)),(X-m)/s];L=np.eye(5)*10;L[0,0]=1e-9
    return np.c_[np.ones(len(te)),(te[c].values-m)/s]@np.linalg.solve(Z.T@Z+L,Z.T@tr.y.values)
def knn(tr,te):
    c=['gb','sr','gr'];m,s=tr[c].mean(),tr[c].std();A=((tr[c]-m)/s).values;B=((te[c]-m)/s).values;o=[]
    for b,x in zip(B,te.H.values):
        dh=np.minimum(abs(tr.H.values-x),24-abs(tr.H.values-x))/6;z=((A-b)**2).sum(1)+dh**2*.5;i=np.argsort(z)[:15];w=1/(z[i]+.1);o.append((w*tr.sp.values[i]).sum()/w.sum())
    return te.gb.values+np.array(o)
def v3(te,p2):
    g=te.gb.values;k=.3+.7*np.clip((te.sr.values-1)/.5,0,1);s=p2-g
    return g+np.where(s>0,s*k,s)
def outside(x):
    f=os.path.join(ext,'forecasts',x)
    if not ext or not os.path.exists(f+'.csv') or not json.load(open(f+'.json')).get('in_time'): return None
    e=pd.read_csv(f+'.csv');e=e[e.method=='chronos2_wind'].sort_values('timestamp_utc');first=P.slots(dt.date.fromisoformat(x))[0].strftime('%Y-%m-%dT%H:%MZ')
    return e['median'].values.reshape(24,2).mean(1) if len(e)==48 and e.timestamp_utc.iloc[0]==first else None

def main():
    D=now().date()+P.DAY; S=P.slots(D); saved=json.load(open(FILE)) if os.path.exists(FILE) else {}
    if len(S)!=48: print("the clocks change on",D,": no estimate"); return
    if str(D) in saved and not TEST:
        e=saved[str(D)]; gb=P.gb_hourly() if any(h.get('gb_gbp') is None for h in e['hours']) else {}
        if gb and all(P.hour(t) in gb for t in S):    # add the GB price for the chart; the estimate itself is never changed
            for h,t in zip(e['hours'],S[::2]): h['gb_gbp']=round(gb[P.hour(t)],2)
            json.dump(saved,open(FILE,"w"),separators=(",",":")); print("OK added the GB price to the estimate for",D); return
        print("NO CHANGE already made for",D); return
    out=lambda:not TEST and bool(P.sem_hourly(D))
    end=time.time()+110*60
    while True:
        if out(): print("NO CHANGE SEM price for",D,"is already out: too late for an estimate"); return
        gb=P.gb_hourly()
        if all(P.hour(t) in gb for t in S): break
        if TEST or time.time()>end: print("NO CHANGE GB price for",D,"not out"); return
        time.sleep(180)
    d=pd.read_csv(os.path.join(P.OUT,'halfhours.csv')); d=d[d.day<str(D)].copy(); d=d[d.groupby('day').seq.transform('size')==48]; assert d.day.nunique()>=20,'too little history'
    d=d[d.day.isin(sorted(d.day.unique())[-90:])]; d=d[d.groupby('day').gb_price_gbp.transform(lambda v:v.notna().all())]
    rate=float(d.sort_values(['day','seq']).gbp_per_eur.iloc[-1])
    sd,sw=P.irish(D,"demand","demandforecast"),P.irish(D,"wind","windforecast"); gd=P.elexon("forecast/demand/day-ahead",D,"transmissionSystemDemand","&boundary=N"); gw=P.elexon("forecast/generation/wind",D,"generation")
    f=lambda v,k=lambda t:t:[np.nan if v.get(k(t)) is None else float(v[k(t)]) for t in S]
    n=pd.DataFrame({'day':str(D),'seq':range(48),'gb_price_gbp':f(gb,P.hour),'gb_demand_mw':f(gd),'gb_wind_mw':f(gw,P.hour),'sem_wind_mw':f(sw),'sem_demand_mw':f(sd),'gbp_per_eur':rate})
    gaps=int(n.sem_demand_mw.isna().sum()); assert gaps<=20,'too much SEM demand missing'
    jumps=[]                                          # an odd step is noted, not corrected; one twice the limit stops the run
    for c,lo,hi,j in (('gb_price_gbp',-200,2000,None),('gb_demand_mw',10000,60000,5000),('gb_wind_mw',0,35000,5000),('sem_wind_mw',0,7000,700),('sem_demand_mw',2000,8500,900)):
        x=n[c].dropna(); assert c=='sem_demand_mw' or len(x)==48,(c,'missing'); assert x.between(lo,hi).all(),(c,'out of range'); assert j is None or x.diff().abs().max()<=2*j,(c,'jump')
        if j is not None and x.diff().abs().max()>j: k=int(x.diff().abs().idxmax()); jumps.append(f"odd step in {c} at {S[k].astimezone(P.IE):%H:%M} ({x.diff()[k]:+.0f} MW)")
    a=pd.concat([d,n]);piv=a.pivot(index='day',columns='seq',values='sem_demand_mw');sh=piv[piv.index<str(D)].dropna();sh=sh.div(sh.mean(axis=1),axis=0).mean()
    for x,r in piv.iterrows():
        if r.isna().any(): k=r.notna();c=[i for i in r.index[k]][-4:];piv.loc[x]=r.where(k,sh*(r[c]/sh[c]).mean())
    a['sem_demand_mw']=[piv.loc[x,s] for x,s in zip(a.day,a.seq)]
    a['H']=a.seq//2;a['gb']=a.gb_price_gbp/a.gbp_per_eur
    q=a.groupby(['day','H']).agg(y=('sem_price_eur','mean'),gb=('gb','mean'),sd=('sem_demand_mw','mean'),gd=('gb_demand_mw','mean'),sw=('sem_wind_mw','mean'),gw=('gb_wind_mw','mean')).reset_index()
    q['sr']=(q.sd-q.sw)/1000;q['gr']=(q.gd-q.gw)/1000;q['sr2']=q.sr**2;q['sp']=q.y-q.gb
    err=[]
    for x in sorted(d.day.unique())[10:]:             # the likely error, from estimating each past day with earlier days only
        tr,te=q[q.day<x],q[q.day==x]; err+=list(abs(v3(te,(v1(tr,te)+knn(tr,te))/2)-te.y.values))
    tr,te=q[q.day<str(D)],q[q.day==str(D)];p1=v1(tr,te);p2=(p1+knn(tr,te))/2;p3=v3(te,p2);o=outside(str(D))
    assert np.isfinite(p3).all() and abs(p3).max()<2000
    odd=[c for c in('gb','sr','gr') if te[c].min()<tr[c].min() or te[c].max()>tr[c].max()]
    r=lambda v,i:None if v is None else round(float(v[i]),2)
    e={'made_at':dt.datetime.now(P.U).strftime('%Y-%m-%dT%H:%M:%SZ'),'model':'v3','rate':rate,'band80_eur':round(float(np.quantile(err,.8)),1),
       'note':f'{gaps} half hours of SEM demand forecast missing and filled from the usual shape'+('; outside earlier experience: '+', '.join(odd) if odd else '')+(''.join('; '+t for t in jumps)),
       'hours':[{'start':S[2*i].astimezone(P.IE).strftime('%H:%M'),'sem_est_eur':r(p3,i),'v1_eur':r(p1,i),'v2_eur':r(p2,i),'outside_eur':r(o,i),'gb_gbp':r(te.gb.values*rate,i)} for i in range(24)]}
    print(D,"average EUR",round(p3.mean(),2),"GB in EUR",round(te.gb.mean(),2),"error band",e['band80_eur'],"outside",None if o is None else round(o.mean(),2),e['note'])
    if TEST:
        if str(D) in saved: print("saved estimate average",round(np.mean([h['sem_est_eur'] for h in saved[str(D)]['hours']]),2),"largest hourly difference",round(max(abs(h['sem_est_eur']-x) for h,x in zip(saved[str(D)]['hours'],p3)),2))
        return
    if out(): print("NO CHANGE SEM price for",D,"came out first"); return
    saved[str(D)]=e; json.dump(saved,open(FILE,"w"),separators=(",",":")); print("OK saved")
if __name__=="__main__": main()
