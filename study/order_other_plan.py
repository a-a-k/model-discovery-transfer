"""Offline registration from the archived outage sets and model receipts."""
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import sys

PLAN = Path('protocol/order-other.json')
OTHER = 'ts-order-other-service'
ORDER = 'ts-order-service'


def verdict(op, present, extra=False):
    entry = op['predicate']['entry_service']
    needed = {entry, *op['predicate']['mandatory_targets']}
    if extra:
        needed.add(OTHER)
    reached = {entry} & present
    while True:
        new = {y for x, y in op['edges'] if x in reached and y in present} - reached
        if not new:
            assert (needed <= reached) == (needed <= present)
            return int(needed <= reached)
        reached.update(new)


def predict(model, stopped):
    present = {v for k,v in model['frame'] if k not in stopped}
    q, w = [model['operations'][op] for op in ('search','reserve')]
    return [verdict(q,present), verdict(w,present), verdict(w,present,True)]


def build(base):
    data = base/'analysis' if (base/'analysis/windows.csv.gz').is_file() else base/'support'
    archive = data/'windows.csv.gz'
    inputs = data/'inputs' if (data/'inputs').is_dir() else base/'evidence'
    prior = inputs/'train-ticket/results.json'
    model = json.loads((data/'models.json').read_bytes())['train-ticket-r3-model']
    for op in model['operations'].values():
        del op['forecast']
    ids = sorted(dict(model['frame']))
    old = set()
    with gzip.open(archive,'rt') as f:
        for x in csv.DictReader(f):
            if (x['system'],x['r'],x['k']) == ('train-ticket','3','6'):
                old.add(tuple(v for j,v in enumerate(ids) if int(x['mask'],16)>>j&1))
    for key,record in json.loads(prior.read_bytes())['receipts'].items():
        if key.startswith('train-ticket-r3-k6-') and 'fault_mask' in record:
            old.add(tuple(sorted(record['fault_mask']['chosen'])))
    assert all(len(m)==6 and set(m)<=set(ids) for m in old)
    previous = sum(predict(model,m)[1:] == [1,0] for m in old)
    # Hold 14 mandatory singletons up; stop Other, then 5 of the remaining 36.
    numerator = math.comb(36,5)-math.comb(33,2)-previous
    denominator = math.comb(51,6)-len(old)
    salt='STVR-20261222-order-other-v1'
    cells=[]
    def cell(key, pair, stopped):
        cells.append(dict(id=key,seed=pair,stopped=stopped,prediction=predict(model, stopped)))
    for i in range(1,7):
        swap = random.Random(f'{salt}/pair/{i}').randrange(2)
        for j,lane in enumerate('ab'):
            cell(f'pair-{i}-{lane}',i,[OTHER+'#1'] if j==swap else [])
    for i in range(1,9):
        rng=random.Random(f'{salt}/mask/{i}')
        while True:
            m=sorted(rng.sample(ids,6))
            if tuple(m) not in old and predict(model,m)==[1,1,0]:
                cell(f'mask-{i}',100+i,m)
                break
    return dict(salt=salt,model=model,excluded=len(old),excluded_disagreements=previous,
                numerator=numerator,denominator=denominator,cells=cells,
                inputs={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [archive,prior,data/'models.json']})


if __name__=='__main__':
    PLAN.write_text(json.dumps(build(Path(sys.argv[1])),indent=2)+'\n')
