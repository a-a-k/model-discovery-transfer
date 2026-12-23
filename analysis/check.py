"""Offline reproduction of outage and withdrawal results. Python 3.11+, standard library."""
from pathlib import Path
from collections import defaultdict
import csv,gzip,json,random,math,statistics,hashlib
root=Path(__file__).resolve().parent
def rows(path):
    with (root/path).open(encoding='utf8') as stream:return list(csv.DictReader(stream))
def close(a,b):
    assert abs(float(a)-float(b))<1e-10,(a,b)
def reachable(op,live):
    p=op['predicate'];seen={p['entry_service']}&live
    while True:
        new={y for x,y in op['edges'] if x in seen and y in live}-seen
        if not new:return bool(seen) and set(p['mandatory_targets'])<=seen
        seen.update(new)
models=json.loads((root/'models.json').read_bytes())
summ=defaultdict(list);strata=defaultdict(list);robust=defaultdict(list)
records={(r['system'],r['r'],r['k'],r['op'],r['seed']):r for r in rows('series.csv')}
n=0
with gzip.open(root/'windows.csv.gz','rt',encoding='ascii') as f:
    for v in csv.DictReader(f):
        system,r,k,seed,i=[v[x] for x in ['system','r','k','seed','round']]
        m=models[f'{system}-r{r}-model'];frame=dict(m['frame'])
        mask=int(v['mask'],16);assert mask.bit_count()==int(k)
        gone={x for j,x in enumerate(sorted(frame)) if mask>>j&1}
        ids=sorted(frame);random.Random(f'combined-v1/{system}/{r}/icse-rounds/{seed}/{i}').shuffle(ids)
        assert gone==set(ids[:int(k)])
        alive={frame[x] for x in ids if x not in gone}
        hit=sum(frame[x] in ['fineract','ts-order-service'] for x in gone)
        ops=['search','reserve'] if system=='train-ticket' else ['read-account','deposit']
        pred=obs=0
        for op,c,w in zip(ops,['query_http_ok','write_http_ok'],[4,1]):
            key=(system,r,k,op,seed)
            close(m['operations'][op]['forecast']['k'+k]['availability'],records[key]['forecast'])
            g=int(reachable(m['operations'][op],alive))
            y=int(v[c])/(w*(115 if system=='train-ticket' else 1000))
            assert 0<=y<=1 and int(i)==len(summ[key])+1
            summ[key].append((g,y));pred+=g*w/5;obs+=y*w/5
            if records[key]['n']=='250':
                strata[system,r,k,op,str(g),str(hit)].append(y)
                if g:
                    prefix=(system,r,k,op,str(hit))
                    robust[prefix+('all',)].append(y)
                    if v['ready_start']=='1':robust[prefix+('ready_start',)].append(y)
                    if all(v[col]=='1' for col in ['ready_start','ready_end','first_probe_ok','restore_time_known']):
                        robust[prefix+('clean',)].append(y)
        summ[system,r,k,'mix',seed].append((pred,obs));n+=1
assert n==112500 and set(summ)==set(records) and all(len(v)==250 for v in summ.values())
groups=defaultdict(list)
for key,vals in summ.items():
    row=records[key];assert len(vals)==int(row['n'])
    a,b=map(statistics.mean,zip(*vals))
    close(a,row['mask_mean']);close(b,row['live'])
    if len(vals)==250:groups[key[:-1]].append((a,b))
conditions=rows('conditions.csv')
assert len(conditions)==len(groups)==54
for row in conditions:
    group=tuple(row[x] for x in ('system','r','k','op'))
    vals=groups[group];p=float(row['forecast'])
    assert len(vals)==int(row['complete'])
    a,b=map(statistics.mean,zip(*vals))
    sd=statistics.stdev(y for g,y in vals)
    close(sd,row['sd']);close(a,row['mask_mean']);close(b,row['live'])
    close(p-a,row['composition']);close(a-b,row['within']);close(p-b,row['gap'])
    close(sd*(2.063899 if len(vals)==25 else 2.093024)/math.sqrt(len(vals)),row['halfwidth'])
    if row['op']=='mix':print(*group[:3],f'P={100*p:.3f}% L={100*b:.3f}% M={100*a:.3f}%')
for tab,values,keys in [('strata',strata,'path target_stopped'),('sensitivity',robust,'target_stopped scope')]:
    rr=rows(tab+'.csv');assert len(rr)==len(values)
    for row in rr:
        vals=values[tuple(row[x] for x in ('system r k op '+keys).split())]
        assert len(vals)==int(row['n']);close(statistics.mean(vals),row['live'])
        if tab=='strata':assert int(row['zero'])==vals.count(0) and int(row['one'])==vals.count(1)
for name in ['bank-probe','booking-replication','booking-repeat','booking-factor','booking-refresh']:
    path='../results/'+name+'/'
    bank=name=='bank-probe';label='profile' if bank else 'phase'
    for phase in rows(path+('decisions.csv' if bank else 'phases.csv')):
        v=[x for x in rows(path+'pairs.csv') if x[label]==phase[label] and x['complete']=='True']
        gains=[float(x['reduction']) for x in v]
        for x,g in zip(v,gains):
            if bank:close(float(x['reference'])-float(x['short']),g)
            else:
                left,right=('neither','both') if name=='booking-factor' else ('stock','bounded')
                close((int(x[left+'_fault'])-int(x[left+'_pre']))-(int(x[right+'_fault'])-int(x[right+'_pre'])),g)
        w=sum(g>0 for g in gains);assert int(phase['wins'])==w
        if len(v)==6:
            prob=min(1,2*sum(math.comb(6,i) for i in range(w,7))/64)
            close(prob,phase['adjusted_p'])
            print(name,phase[label],w,'of 6, adjusted p',prob)
        else:
            assert not phase['adjusted_p']
            print(name,phase[label],len(v),'complete pairs, test unavailable')
print('OK. Archived observations, masks, completed-series estimates, strata and paired tests verified.')
