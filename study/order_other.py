"""One independent prospective validation deployment. GitHub Actions only."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import requests

from .campaign import precondition
from .combined_campaign import physical_contract, schedule, send_block
from .combined_faults import KUBE, invoke, stop, verify_stop
from .combined_score import http_outcome
from .icse_replication import controlled_block, measure_block, stable_inventory
from .live import EVIDENCE, Load, read_client_events, require_actions, save
from .order_other_plan import PLAN, predict
from .round_recovery import restore_round

SYSTEM='train-ticket'
OUT=Path('publication/result.json')


def security(user):
    # Out of band; do not log the synthetic identifier or response body.
    try:
        svc=json.loads(invoke([*KUBE,'get','svc','ts-security-service','-o','json']))['spec']
        url=f"http://{svc['clusterIP']}:{svc['ports'][0]['port']}/api/v1/securityservice/securityConfigs/{user}"
        with requests.Session() as client:
            client.trust_env=False
            r=client.get(url,timeout=2,allow_redirects=False)
            try:
                status=r.json().get('status') if isinstance(r.json(),dict) else None
            except ValueError:
                status=None
            return dict(http=r.status_code, accepted=status==1)
    except (requests.RequestException,KeyError,ValueError,subprocess.SubprocessError) as error:
        return dict(error=type(error).__name__)


def identity_check(proof):
    return dict(time=proof['observed_at'],absent=len(proof['absent']),alive=len(proof['alive']),
                unready=len(proof['unready_survivors']))


def reconcile(rows, events, audit):
    writes=[r for r in rows if r['op']=='reserve']
    def col(r,key):
        return audit.get(r['id'],{}).get(key)
    return dict(matches=sum(col(r,'effect') is True for r in writes),
                confirmed=sum(col(r,'effect') is True and events[r['id']]['ack'] for r in writes),
                unknown=sum(col(r,'effect') is None for r in writes),
                duplicate=sum((col(r,'count') or 0)>1 for r in writes))


def collect(load,label,rows,batch,inventory=None,chosen=None):
    raw=send_block(load,label,batch,rows)
    after=identity_check(verify_stop(inventory,chosen,timeout=10)) if inventory else None
    obs=measure_block(label,raw)
    if not obs['complete']:
        raise ValueError('incomplete delivery')
    folder=EVIDENCE/'blocks'/label
    events={e['id']:e for e in read_client_events(folder/'client.jsonl') if e['event']=='finish'}
    block=dict(start=raw['started_at'],end=raw['ended_at'],after=after,
               first=min(e['started_ms'] for e in events.values())/1000)
    for op,n in [('search',460),('reserve',115)]:
        data=[e for e in events.values() if e['op']==op]
        assert len(data)==n and all(http_outcome(e) is not None for e in data)
        block[op]=dict(n=n,http=sum(http_outcome(e) for e in data),ack=sum(e['ack'] for e in data),
                       codes=dict(Counter(str(e['status'] or 'transport-'+str(e.get('error_code'))) for e in data)))
    block['security']=security(next(r['user'] for r in rows if r['op']=='reserve'))
    for sec in ([20,150] if label=='test' else [20]):
        time.sleep(max(0,raw['ended_at']+sec-time.time()))
        key=f'sql{sec}'
        try:
            block[key]=reconcile(rows,events,load.fixtures.audit(rows))
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            block[key]=dict(unknown=115,error=type(error).__name__)
        block[key]['lag']=round(time.time()-raw['ended_at'],3)
    return block


def run(name):
    require_actions()
    plan=json.loads(PLAN.read_bytes())
    cell=next(x for x in plan['cells'] if x['id']==name)
    chosen=cell['stopped']
    assert cell['prediction']==predict(plan['model'],chosen)
    start=time.monotonic()
    result=dict(cell=cell,plan_hash=hashlib.sha256(PLAN.read_bytes()).hexdigest(),
                run=os.environ['GITHUB_RUN_ID'],sha=os.environ['GITHUB_SHA'],
                attempt=os.environ['GITHUB_RUN_ATTEMPT'],cpus=os.cpu_count(),stages={})
    def stage(name):
        result['phase']=name
        result['stages'][name]=round(time.monotonic()-start,3)
        print('PHASE',name,result['stages'][name],flush=True)
        save(OUT,result)
    stage('deploy')
    try:
        subprocess.run(['bash','scripts/train-ticket.sh','up','full','3'],check=True)
        pods=json.loads(invoke([*KUBE,'get','pods','-o','json']))['items']
        result['images']={p['metadata']['labels'].get('app','unknown'):
                          [c.get('imageID','').split('@')[-1] for c in p['status'].get('containerStatuses',[])]
                          for p in pods if p['metadata']['labels'].get('app') in
                          ('ts-order-other-service','ts-security-service','ts-preserve-service')}
        stage('warm')
        load=Load(SYSTEM,cell['seed'],'additional-'+name)
        batch=schedule(SYSTEM,'segment','full')
        precondition(load)
        for i in (1,2):
            controlled_block(load,batch,f'warm-{i}',i)
        time.sleep(60)
        stage('fixtures')
        load.fixtures.refresh_ticket_identity()
        rows={label:physical_contract(load,label,batch,i) for i,label in enumerate(['intact','test','restored'],3)}
        stage('baseline')
        result['intact']=collect(load,'intact',rows['intact'],batch)
        inventory=stable_inventory(SYSTEM,3,51)
        assert sorted([s['id'],s['service']] for s in inventory['slots'])==sorted(plan['model']['frame'])
        stage('intervention')
        result['command']=time.time()
        proof=stop(inventory,chosen) if chosen else verify_stop(inventory,[])
        result['before']=identity_check(proof)
        stage('test')
        try:
            result['test']=collect(load,'test',rows['test'],batch,inventory,chosen)
        finally:
            stage('restore')
            if chosen:
                restore_round(SYSTEM,3,inventory,chosen,[])
            stable_inventory(SYSTEM,3,51)
        time.sleep(60)
        stage('recovery')
        result['restored']=collect(load,'restored',rows['restored'],batch)
        stage('complete')
    except Exception as error:
        result['failure']=type(error).__name__
        raise
    finally:
        result['elapsed_s']=round(time.monotonic()-start,3)
        save(OUT,result)


if __name__=='__main__':
    run(sys.argv[1])
