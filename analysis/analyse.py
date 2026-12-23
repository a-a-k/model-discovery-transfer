"""Reproduce the repeated-outage tables. Python 3.11+ standard library.
Usage: python analysis/analyse.py [INPUT_DIR [OUTPUT_DIR]]
Input directories fineract/ and train-ticket/ each contain results.json and state.json.gz.
"""
import csv,gzip,hashlib,json,random,sys
from collections import Counter,defaultdict
from pathlib import Path
from statistics import mean,stdev
here=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else here/'inputs'
out=Path(sys.argv[2]) if len(sys.argv)>2 else here.parent/'.run'/'recalculated'
out.mkdir(exist_ok=True,parents=True)
models=json.loads((here/'models.json').read_bytes())
def table(name,rows):
    with (out/name).open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)
def reachable(m,alive):
    entry=m['predicate']['entry_service']
    seen={entry}&alive
    while True:
        add={b for a,b in m['edges'] if a in seen and b in alive}-seen
        if not add:break
        seen.update(add)
    return entry in seen and set(m['predicate']['mandatory_targets'])<=seen
robust=[];summary=[];series=[];strata=[];provenance={}
def analyse(system):
    path=src/system/'state.json.gz'
    with gzip.open(path) as f:x=json.load(f)
    assert x['system']==system and x['target']==250 and x['mode']=='full'
    result=(src/system/'results.json').read_bytes()
    assert hashlib.sha256(result).hexdigest()==x['forecast_results_sha256']
    receipts=json.loads(result)['receipts']
    p=provenance[system]={k:v for k,v in x.items() if k!='series'}
    p['state_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    splits=defaultdict(list);aggregate=defaultdict(list);by=defaultdict(list);checks=Counter();errors=Counter()
    ops=('read-account','deposit') if system=='fineract' else ('search','reserve')
    for row in x['series'].values():
        r,k,s=row['replicas'],row['stopped'],row['seed']
        key=f'{system}-r{r}-model'
        model=models[key];frame=dict(model['frame']);contract=model['operations']
        assert model['frame']==receipts[key]['sample_frame'] and len(frame)==row['slots']
        assert all(contract[o]['forecast']==receipts[key]['forecast']['operations'][o]['pbs'] for o in ops)
        assert all(row['forecast'][o]==contract[o]['forecast'][f'k{k}']['availability'] for o in ops)
        errors.update(e.get('phase','unknown') for e in row['errors'])
        size=len(row['rounds'])
        assert 0<size<=250
        vals=defaultdict(list);mixed=[]
        for i,z in enumerate(row['rounds'],1):
            assert i==z['round']
            ids=sorted(frame)
            random.Random(f'combined-v1/{system}/{r}/icse-rounds/{s}/{i}').shuffle(ids)
            assert sorted(ids[:k])==z['chosen']
            bef,aft=z['confirmed_before'],z['confirmed_after']
            assert all(len(v['absent'])==k and v['surviving_instances']==len(frame)-k for v in [bef,aft])
            assert bef['survivor_ids_sha256']==aft['survivor_ids_sha256']
            checks['windows']+=1
            checks['unready_before']+=bool(bef['unready_survivors'])
            checks['unready_after']+=bool(aft['unready_survivors'])
            checks['no_restore_time']+='restore_seconds' not in z
            checks['retried_probe']+=bool(z['precheck']['previous_failed_probes'])
            obs=z['observed']
            assert obs['attempts']==obs['offered']==(5000 if system=='fineract' else 575)
            assert obs['http_timeout_seconds']==2 and obs['max_start_delay_ms']<=2000
            checks['requests']+=obs['attempts']
            alive={frame[a] for a in ids[k:]}
            hit=sum(frame[a] in ('fineract','ts-order-service') for a in ids[:k])
            for op,w in zip(ops,[.8,.2]):
                codes=obs['codes'][op]
                assert sum(codes.values())==round(w*obs['attempts'])
                checks['http_4xx']+=sum(v for c,v in codes.items() if c.startswith('4'))
                g=int(reachable(contract[op],alive));live=obs['http'][op]
                vals[op].append((g,live))
                if size==250:
                    by[r,k,op,g,hit].append(live)
                    if g:
                        splits[r,k,op,hit,'all'].append(live)
                        if not bef['unready_survivors']:splits[r,k,op,hit,'ready_start'].append(live)
                        if not bef['unready_survivors'] and not aft['unready_survivors'] and 'restore_seconds' in z and not z['precheck']['previous_failed_probes']:
                            splits[r,k,op,hit,'clean'].append(live)
            mix=[sum(vals[o][-1][j]*w for o,w in zip(ops,[.8,.2])) for j in (0,1)]
            assert abs(obs['overall']-mix[1])<1e-9
            vals['mix'].append(mix)
        for op,values in vals.items():
            a,b=map(mean,zip(*values))
            f=row['forecast'].get(op,sum(w*row['forecast'][o] for o,w in zip(ops,[.8,.2])))
            series.append(dict(system=system,r=r,k=k,op=op,seed=s,n=size,forecast=f,mask_mean=a,live=b))
            aggregate[r,k,op].append((size,f,a,b))
    for (r,k,op,hit,scope),v in sorted(splits.items()):
        robust.append(dict(system=system,r=r,k=k,op=op,target_stopped=hit,scope=scope,n=len(v),live=mean(v)))
    p['checks']=dict(checks);p['interruptions_by_phase']=dict(errors)
    for (r,k,op),v in sorted(aggregate.items()):
        assert len(v)==25 and len(set(y[1] for y in v))==1
        a=[y for y in v if y[0]==250];n=len(a)
        f=a[0][1];g=mean(y[2] for y in a);b=mean(y[3] for y in a);sd=stdev(y[3] for y in a)
        # Two-sided .975 Student quantiles, df 19..24
        t={20:2.093024,21:2.085963,22:2.079614,23:2.073873,24:2.068658,25:2.063899}[n]
        h=t*sd/n**.5
        total=sum(y[0] for y in v);obs=sum(y[0]*y[3] for y in v)
        summary.append(dict(system=system,r=r,k=k,op=op,complete=n,recorded=total,forecast=f,live=b,sd=sd,halfwidth=h,gap=f-b,mask_mean=g,composition=f-g,within=g-b,all_observed=obs/total,lower=obs/6250,upper=(obs+6250-total)/6250))
    for (r,k,op,g,hit),v in sorted(by.items()):
        strata.append(dict(system=system,r=r,k=k,op=op,path=g,target_stopped=hit,n=len(v),live=mean(v),zero=v.count(0),one=v.count(1)))
for system in ('fineract','train-ticket'):analyse(system)
table('sensitivity.csv',robust);table('conditions.csv',summary);table('series.csv',series);table('strata.csv',strata)
(out/'audit.json').write_text(json.dumps(provenance,indent=2)+'\n')
print({s:v['checks'] for s,v in provenance.items()})
