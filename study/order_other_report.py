"""Offline adjudication of the predeclared Train Ticket validation. Python 3.11+."""
from datetime import datetime
import hashlib
import json
from collections import Counter
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT/'protocol/order-other.json'
HERE = ROOT/'results/order-other'
REV = 'ef6c424f7a03240517150b9fa5946cf5271d9b72'
RUN = '51130189435'


def intact(block):
    audit = block['sql20']
    return (block['search']['ack'] >= 456 and audit['confirmed'] >= 114
            and audit['unknown'] == audit['duplicate'] == 0)


def check_block(b, test):
    for key, n in [('search',460), ('reserve',115)]:
        op=b[key]
        assert op['n']==sum(op['codes'].values())==n
        assert 0 <= op['ack'] <= op['http'] <= n
    assert b['start']-0.1 <= b['first'] <= b['end']
    for delay in ([20,150] if test else [20]):
        sql=b['sql'+str(delay)]
        assert sql['lag'] >= delay-0.01
        if 'matches' in sql:
            assert 0<=sql['confirmed']<=min(sql['matches'],b['reserve']['ack'])
            assert sql['matches']+sql['unknown']<=115


def inspect(row, cell, digest):
    assert row['sha']==REV and str(row['run'])==RUN and str(row['attempt'])=='1'
    assert row['cell']==cell and row['plan_hash']==digest
    for key in ('intact','test','restored'):
        if key in row:
            check_block(row[key], key=='test')
    if 'test' not in row:
        return False
    b=row['test']
    assert row['command']<=row['before']['time']<=b['first']<=b['after']['time']+0.1
    n=len(cell['stopped'])
    for x in (row['before'],b['after']):
        assert x['alive']==51-n and x['absent']==n
    ok=intact(row['intact'])
    if cell['id'].startswith('pair-'):
        ok &= row['before']['unready']==b['after']['unready']==0
        ok &= b['search']['ack']>=456
        if not n:
            ok &= intact(b) and b['sql150'].get('confirmed',0)>=114 and not (b['sql150']['unknown'] or b['sql150']['duplicate'])
    return bool(ok)


def analyse(rows,plan,digest):
    cells={c['id']:c for c in plan['cells']}
    assert len(cells)==20 and rows.keys()<=cells.keys()
    qualified={k:inspect(v,cells[k],digest) for k,v in rows.items()}
    pairs=[]
    for i in range(1,7):
        a,b=sorted([f'pair-{i}-a',f'pair-{i}-b'],key=lambda k:len(cells[k]['stopped']))
        assert cells[a]['stopped']==[] and cells[b]['stopped']==['ts-order-other-service#1']
        if all('test' in rows.get(k,{}) for k in [a,b]):
            pairs.append([rows[k]['test']['reserve']['http'] for k in [a,b]])
    wins=sum(a>b for a,b in pairs)
    p=sum(math.comb(6,j) for j in range(wins,7))/64 if len(pairs)==6 else None
    usable=lambda prefix:all(qualified.get(k,False) for k in cells if k.startswith(prefix))
    h1=usable('pair-') and wins==6 and all(b==0 for a,b in pairs)
    q=plan['numerator']/plan['denominator']
    assert plan['numerator']==math.comb(36,5)-math.comb(33,2)-plan['excluded_disagreements']
    assert plan['denominator']==math.comb(51,6)-plan['excluded']
    mask=[k for k in cells if k.startswith('mask-')]
    assert len(mask)==8 and all(cells[k]['prediction']==[1,1,0] for k in mask)
    y=[rows[k]['test']['reserve']['http'] for k in mask if 'test' in rows.get(k,{})]
    mean=statistics.mean(1-2*v/115 for v in y) if len(y)==8 else None
    low=mean-math.sqrt(2*math.log(40)/8) if mean is not None else None
    return dict(missing=sorted(cells.keys()-rows.keys()),failed_control_or_missing_measurement=sorted(k for k,v in qualified.items() if not v),
                incomplete_recovery_or_setup=sorted(k for k,r in rows.items() if r['phase']!='complete'),
                pairs_sham_off=pairs,strict_decreases=wins,sign_p=p,complete_loss=h1,
                new_mask_http=y,share=q,conditional_gain=mean,conditional_lower=low,
                population_gain_pp=None if mean is None else 100*q*mean,
                population_lower_pp=None if low is None else 100*q*low,
                improvement=usable('mask-') and low is not None and low>0)


def diagnostics(rows):
    groups = {}
    for key, r in sorted(rows.items()):
        name = 'six' if key.startswith('mask-') else 'off' if r['cell']['stopped'] else 'sham'
        for block, group in [('intact', 'baseline'), ('test', name), ('restored', 'recovery')]:
            if block in r:
                groups.setdefault(group, []).append(r[block])
    results = {}
    for name, blocks in groups.items():
        item = results[name] = {'deployments': len(blocks)}
        for op in ('search','reserve'):
            item[op] = dict(ack=sum(b[op]['ack'] for b in blocks),
                            codes=dict(sum((Counter(b[op]['codes']) for b in blocks),Counter())))
        for sql in ('sql20','sql150'):
            known=[b[sql] for b in blocks if sql in b]
            if known:
                item[sql]={k:sum(t.get(k,0) for t in known) for k in
                           ('matches','confirmed','unknown','duplicate')}
        item['security_http']=dict(Counter(str(b['security'].get('http','error')) for b in blocks))
    return results


def main():
    assert __debug__
    data=PLAN.read_bytes().replace(b'\r\n',b'\n')
    rows={p.stem:json.loads(p.read_bytes()) for p in (HERE/'observations').glob('*.json')}
    assert rows
    s=analyse(rows,json.loads(data),hashlib.sha256(data).hexdigest())
    jobs=json.loads((HERE/'jobs.json').read_bytes())
    assert len(jobs)==20 and {j['name'] for j in jobs}=={'measure ('+c['id']+')' for c in json.loads(data)['cells']}
    dt=datetime.fromisoformat
    s.update(job_seconds=sum((dt(j['completedAt'])-dt(j['startedAt'])).total_seconds() for j in jobs),
             parallel_span_seconds=(max(dt(j['completedAt']) for j in jobs)-min(dt(j['startedAt']) for j in jobs)).total_seconds(),
             job_failures=[j['name'] for j in jobs if j['conclusion']!='success'])
    s['diagnostics']=diagnostics(rows)
    setup=json.loads((HERE/'preparation.json').read_bytes())
    assert set(setup)==set(rows)
    s['preparation_blocks']=sum(len(lane) for lane in setup.values())
    s['contact_incidents']=sum(len(o['incidents']) for lane in setup.values() for o in lane)
    print(json.dumps(s,indent=2))
    if (HERE/'summary.json').exists():
        assert json.loads((HERE/'summary.json').read_bytes())==s


if __name__=='__main__':
    main()
