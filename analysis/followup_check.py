"""Independent checks of sampling frame, direct baseline and audit-horizon robustness."""
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import subprocess
import sys

BASE=Path(__file__).resolve().parent
plan=json.loads((BASE.parent/'protocol/order-other.json').read_bytes())
assert __debug__
for name in ['windows.csv.gz','models.json']:
    assert hashlib.sha256((BASE/name).read_bytes()).hexdigest()==plan['inputs'][name]
model=json.loads((BASE/'models.json').read_bytes())['train-ticket-r3-model']
for op in model['operations'].values():
    del op['forecast']
assert model==plan['model']
frame=dict(model['frame'])
ids=sorted(frame)
prior=json.loads((BASE.parent/'results/order-other/source-sets.json').read_bytes())
old={tuple(sorted(m)) for m in prior.values()}
with gzip.open(BASE/'windows.csv.gz','rt') as stream:
    for r in csv.DictReader(stream):
        if (r['system'],r['r'],r['k'])==('train-ticket','3','6'):
            old.add(tuple(v for i,v in enumerate(ids) if int(r['mask'],16)>>i&1))
assert all(len(m)==len(set(m))==6 and set(m)<=set(ids) for m in old)
if len(sys.argv)>1:
    raw=Path(sys.argv[1]).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==plan['inputs']['results.json']
    rec=json.loads(raw)['receipts']
    assert {k:v['fault_mask']['chosen'] for k,v in rec.items() if k.startswith('train-ticket-r3-k6-') and 'fault_mask' in v}==prior
other='ts-order-other-service'
def direct(mask):
    present={s for k,s in frame.items() if k not in mask}
    def needs(op):
        d=model['operations'][op]['predicate']
        return {d['entry_service'],*d['mandatory_targets']}
    search,book=needs('search'),needs('reserve')
    assert search<=book and other not in book and len(book)==15
    assert sorted(list(frame.values()).count(x) for x in book)==[1]*14+[3]
    return [int(s<=present) for s in (search,book,book|{other})]
assert len(old)==plan['excluded']==6252
assert sum(direct(m)==[1,1,0] for m in old)==plan['excluded_disagreements']==138
assert math.comb(len(ids),6)-len(old)==plan['denominator']
assert math.comb(36,5)-math.comb(33,2)-138==plan['numerator']
for cell in plan['cells']:
    bits=cell['id'].split('-')
    i=int(bits[1])
    rng=random.Random(f"{plan['salt']}/{bits[0]}/{i}")
    if bits[0]=='pair':
        stopped=[other+'#1'] if rng.randrange(2)=='ab'.index(bits[2]) else []
    else:
        while True:
            stopped=sorted(rng.sample(ids,6))
            if tuple(stopped) not in old and direct(stopped)==[1,1,0]:
                break
    assert stopped==cell['stopped'] and direct(stopped)==cell['prediction']
print('Sampling and 20 assigned predictions OK')
for campaign, expected in [('repeat',[(4,415,14,14),(14,328,37,37)]),('replication',[(105,314,7,7),(1,419,21,21)])]:
    with (BASE.parent/'results'/('booking-'+campaign)/'outcomes.csv').open() as stream:
        rows=[r for r in csv.DictReader(stream) if r['window']=='fault']
    for phase,target in zip(['early','late'],expected):
        arms=['stock','bounded']
        data={(r['pair'],r['arm']):r for r in rows if r['phase']==phase}
        pairs=sorted(set.intersection(*[{i for i,a in data if a==arm} for arm in arms]))
        assert len(pairs)==(6 if campaign=='repeat' else 5)
        def counts(drop):
            return tuple(sum(int(data[i,arm]['no_ack_match_'+t+'s']) for i in pairs if i!=drop)
                         for arm in arms for t in ('20','150'))
        assert counts(None)==target
        def flip(a,b,c,d):
            return (a-c)*(b-d)<0
        robust=sum(flip(*counts(i)) for i in pairs)
        if campaign=='repeat':
            assert robust==6
        print(campaign,phase,'pairs',pairs,'stock20/150 capped20/150',target,'flips dropping one pair',robust)
subprocess.run([sys.executable,str(BASE.parent/'study/order_other_report.py')],check=True)
print('Follow-up checks OK')
