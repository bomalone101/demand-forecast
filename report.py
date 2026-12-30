import csv, sys, datetime as dt
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
day, prices, flows, out = sys.argv[1:5]
plt.rcParams.update({'font.family': ['Liberation Sans', 'DejaVu Sans'], 'font.size': 8.5, 'pdf.fonttype': 42, 'axes.edgecolor': '#999',
  'axes.spines.top': False, 'axes.spines.right': False, 'axes.spines.left': False, 'axes.grid': True, 'axes.grid.axis': 'y',
  'grid.color': '#e4e4e4', 'axes.axisbelow': True, 'xtick.color': '#555', 'ytick.color': '#555', 'ytick.left': False})
INK, MUT, SEM, GB, LK = '#1c1c1c', '#5c5c5c', '#2a78d6', '#eb6834', ['#1baf7a', '#eda100', '#4a3aa7']
nan = float('nan'); num = lambda v: float(v) if v not in ('', None) else nan
load = lambda p: sorted((r for r in csv.DictReader(open(p)) if r['day'] == day), key=lambda r: int(r['seq']))
P, F = load(prices), load(flows)
assert len(P) == 48 and len(F) in (0, 48), (len(P), len(F))
t = [r['start'] for r in P]; X = range(48); ok = lambda v: v == v
sem = [num(r['sem_price_eur']) * num(r['gbp_per_eur']) for r in P]; gb = [num(r['gb_price_gbp']) for r in P]
gap = [a - b for a, b in zip(sem, gb)]
col = lambda k: [num(r[k]) for r in P]
sd, gd, sw, gw = col('sem_demand_mw'), col('gb_demand_mw'), col('sem_wind_mw'), col('gb_wind_mw')
f = lambda k: [num(r[k]) for r in F]
link = [[a - b for a, b in zip(f(i), f(o))] for i, o in (('moyle_gb_to_ni', 'moyle_ni_to_gb'), ('ewic_gb_to_ie', 'ewic_ie_to_gb'), ('greenlink_gb_to_ie', 'greenlink_ie_to_gb'))]
net = [sum(v) for v in zip(*link)]
peak = lambda v: max((x for x in v if ok(x)), default=nan)
pct = lambda a, b: [100 * x / y if ok(x) and ok(y) and y else nan for x, y in zip(a, b)]
prov = any(r.get('gb_basis') == 'hourly' for r in P); sprov = any(r.get('sem_basis') == 'hourly' for r in P)
hourly = ' and '.join(n for n, v in (('SEM', sprov), ('GB', prov)) if v)
date = dt.date.fromisoformat(day); nice = f"{date:%A} {date.day} {date:%B %Y}"
money = lambda v: f"£{v:,.2f}"; sign = lambda v: ('−' if v < 0 else '+') + f"{abs(v):.2f}"
EDGE = 3  # GBP/MWh: a smaller gap is treated as too close to call
exp = [0 if abs(g) < EDGE else (1 if g > 0 else -1) for g in gap]
WORD = {1: 'Into Ireland', -1: 'To GB', 0: 'Too close'}
def spans(v):
    out, i = [], 0
    while i < 48:
        j = i
        while j < 48 and exp[j] == exp[i]: j += 1
        if exp[i] == v: out.append((t[i], t[j] if j < 48 else '23:00', j - i))
        i = j
    out = [x for x in out if x[2] > 1] or out
    out = sorted(sorted(out, key=lambda x: -x[2])[:3], key=lambda x: t.index(x[0]))
    return ', '.join(f'{a} to {b}' for a, b, _ in out)
avg = sum(gap) / 48; w = max(X, key=lambda i: abs(gap[i]))
head = (f"SEM clears {money(abs(avg))}/MWh {'below' if avg < 0 else 'above'} GB on average. Widest gap at {t[w]},\n"
        f"when SEM is {money(abs(gap[w]))} {'cheaper' if gap[w] < 0 else 'dearer'}.")
if F:
    i, o = max(X, key=lambda k: net[k]), min(X, key=lambda k: net[k])
    head += (f" Net flow into Ireland peaks at {net[i]:,.0f} MW at {t[i]}." if net[i] > 0 else '') + (f"\nNet flow to GB peaks at {-net[o]:,.0f} MW at {t[o]}." if net[o] < 0 else '')
else:
    head = head.replace(',\nwhen SEM is ', ': SEM ')
    for v, lab in ((1, 'Flow into Ireland looks likely mainly '), (-1, 'Flow to GB looks likely mainly ')):
        if v in exp: head += '\n' + lab + spans(v) + '.'
low = [i for i in X if ok(sw[i])]; lw = min(low, key=lambda i: sw[i]) if low else None

def page(pdf):
    fig = plt.figure(figsize=(8.27, 11.69)); fig.text(.08, .955, 'SEM vs GB power', size=20, weight='bold', color=INK)
    fig.text(.08, .937, nice + '. Trading day 23:00 to 23:00, Irish time.', size=9.5, color=MUT); return fig
def ax(fig, y, h, title, sub, keys, x=.08, wd=.86):
    a = fig.add_axes([x + .035, y, wd - .035, h]); a.set_xlim(-.6, 47.6)
    fig.text(x, y + h + .027, title, size=10.5, weight='bold', color=INK); fig.text(x, y + h + .012, sub, size=8, color=MUT)
    for n, (lab, c) in enumerate(reversed(keys)):
        fig.text(x + wd - n * .085, y + h + .027, lab, size=8.5, weight='bold', color=c, ha='right')
    s = 8 if wd < .5 else 4; a.set_xticks([i - .5 for i in range(2, 48, s)], [t[i] for i in range(2, 48, s)]); return a
with PdfPages(out) as pdf:
    fig = page(pdf); fig.text(.08, .922, head, size=11, color=INK, va='top', linespacing=1.45)
    if hourly: fig.text(.94, .955, hourly + ' prices provisional (hourly)', size=9, weight='bold', color='#b3261e', ha='right')
    k = [('SEM average', money(sum(sem) / 48)), ('GB average', money(sum(gb) / 48)), ('SEM dearer in', f"{sum(g > 0 for g in gap)} of 48 half hours"),
         ('Lowest Irish wind', f"{sw[lw]:,.0f} MW at {t[lw]}" if low else 'No forecast')]
    for n, (a_, b_) in enumerate(k):
        fig.text(.08 + n * .2, .842, a_, size=8.5, color=MUT); fig.text(.08 + n * .2, .823, b_, size=12, weight='bold', color=INK)
    a = ax(fig, .635, .125, 'Day-ahead price', '£/MWh', [('SEM', SEM), ('GB', GB)]); a.plot(X, sem, color=SEM, lw=1.8); a.plot(X, gb, color=GB, lw=1.8); a.set_ylim(min(0, min(sem + gb)))
    a = ax(fig, .465, .095, 'Price gap, SEM minus GB', '£/MWh. Above the line SEM is dearer; below it GB is.', [])
    a.bar(X, gap, .8, color=[SEM if g > 0 else GB for g in gap]); a.axhline(0, color='#777', lw=.8)
    if F:
        a = ax(fig, .275, .115, 'Interconnector flow into Ireland', 'MW. Above the line flows to Ireland; below it to GB. Dashed: combined limit.', [('Moyle', LK[0]), ('EWIC', LK[1]), ('Greenlink', LK[2])])
        up, dn = [0] * 48, [0] * 48
        for v, c in zip(link, LK):
            a.bar(X, v, .8, bottom=[up[i] if v[i] >= 0 else dn[i] for i in X], color=c)
            up = [u + max(x, 0) for u, x in zip(up, v)]; dn = [d + min(x, 0) for d, x in zip(dn, v)]
        cap = lambda ks: [sum(v) for v in zip(*(f('cap_' + k) for k in ks))]
        a.step(X, cap(['moyle_gb_to_ni', 'ewic_gb_to_ie', 'greenlink_gb_to_ie']), where='mid', color='#555', lw=1, ls='--')
        a.step(X, [-v for v in cap(['moyle_ni_to_gb', 'ewic_ie_to_gb', 'greenlink_ie_to_gb'])], where='mid', color='#555', lw=1, ls='--'); a.axhline(0, color='#777', lw=.8)
    else:
        C = {1: LK[0], -1: '#b8431a', 0: '#b5b5b5'}
        a = ax(fig, .275, .115, 'Expected flow direction, from prices only', f'Direction, not size. A gap under £{EDGE}/MWh is too close to call. Link limits, outages and later prices are not included.', [])
        a.bar(X, [e or .12 for e in exp], .92, bottom=[0 if e else -.06 for e in exp], color=[C[e] for e in exp]); a.axhline(0, color='#777', lw=.8)
        a.set_ylim(-1.35, 1.35); a.set_yticks([]); a.grid(False)
        fig.text(.94, .275 + .115 + .027, 'Flow auction runs at about 17:30', size=8.5, color=MUT, ha='right')
        a.text(-.6, 1.12, 'Into Ireland', size=8.5, weight='bold', color=C[1]); a.text(-.6, -1.3, 'To GB', size=8.5, weight='bold', color=C[-1])
    a = ax(fig, .105, .1, 'Demand forecast', '% of each market’s own peak', [('SEM', SEM), ('GB', GB)], .08, .4)
    a.plot(X, pct(sd, [peak(sd)] * 48), color=SEM, lw=1.6); a.plot(X, pct(gd, [peak(gd)] * 48), color=GB, lw=1.6)
    a = ax(fig, .105, .1, 'Wind forecast', '% of forecast demand', [('SEM', SEM), ('GB', GB)], .54, .4); a.plot(X, pct(sw, sd), color=SEM, lw=1.6); a.plot(X, pct(gw, gd), color=GB, lw=1.6); a.set_ylim(0)
    foot = ('Unofficial summary for information only; not for operational decisions. ' + ('Flows are Intraday Auction 1 results, not live flows.' if F else 'Expected flow is a simple price rule, not a forecast of MW.') + '\n'
            'GB wind leaves out smaller, locally connected farms, so its share is understated.\n'
            f"Sources: SEMOpx, {'N2EX hourly auction via NESO' if prov else 'EPEX SPOT'}, ECB (€1 = £{P[0]['gbp_per_eur']}), EirGrid/SONI, Elexon.\n{'Supported by National Energy SO Open Data. ' if prov else ''}Market data may be licensed for internal use only.")
    fig.text(.08, .032, foot, size=7, color=MUT, linespacing=1.5); fig.text(.94, .025, '1 of 2', size=7.5, color=MUT, ha='right'); pdf.savefig(fig)
    fig = page(pdf); g = lambda v, s='{:,.0f}': s.format(v).replace('-', '−') if ok(v) else '–'
    H = ['Start', 'SEM\n£/MWh', 'GB\n£/MWh', 'Gap\n£/MWh', 'SEM\ndemand', 'GB\ndemand', 'SEM\nwind', 'GB\nwind', ] + (['Moyle\nMW', 'EWIC\nMW', 'Greenlink\nMW', 'Net flow\nMW'] if F else ['', '', '', 'Expected\nflow'])
    xs = [.08] + [.105 + .0759 * n for n in range(1, 12)]; y = .905
    for x, h in zip(xs, H): fig.text(x if x == .08 else x, y, h, size=7.5, weight='bold', color=INK, ha='left' if x == .08 else 'right', va='bottom')
    for i in X:
        y = .891 - i * .0168
        if i % 2 == 0: fig.add_artist(plt.Rectangle((.07, y - .0046), .885, .0168, color='#f4f4f4', lw=0, zorder=0))
        row = [t[i], f'{sem[i]:.2f}', f'{gb[i]:.2f}', sign(gap[i]), g(sd[i]), g(gd[i]), g(sw[i]), g(gw[i])] + ([g(v[i]) for v in link] + [g(net[i])] if F else ['', '', '', WORD[exp[i]]])
        for n, (x, v) in enumerate(zip(xs, row)): fig.text(x, y, v, size=8, ha='left' if n == 0 else 'right', color=(SEM if gap[i] > 0 else '#b8431a') if n == 3 else INK, weight='bold' if n in (0, 3) else 'normal')
    fig.text(.08, .045, 'Demand, wind and flows in MW. ' + ('Flows: positive is into Ireland or Northern Ireland, negative is to GB.' if F else f'Expected flow follows the price gap; under £{EDGE}/MWh is too close to call.') + '\nGB wind is published hourly, so both half hours show the same figure. A dash means not published.' + (f' {hourly} prices are hourly here too.' if hourly else ''), size=7, color=MUT, linespacing=1.5)
    fig.text(.94, .025, '2 of 2', size=7.5, color=MUT, ha='right'); pdf.savefig(fig); pdf.infodict()['Title'] = 'SEM vs GB power, ' + nice
