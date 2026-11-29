import http from 'k6/http';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';

const fixtures = new SharedArray('attempts', () => JSON.parse(open(__ENV.INPUT)).rows);
const settings = new SharedArray('settings', () => [JSON.parse(open(__ENV.INPUT)).settings])[0];
export const options = {
  scenarios: { traffic: {executor:'constant-arrival-rate', rate:fixtures.length,
    timeUnit:settings.seconds+'s', duration:settings.seconds+'s', preAllocatedVUs:settings.preallocated || 12,
    maxVUs:settings.max_vus || 64, gracefulStop:(settings.deadline+2)+'s'} },
  discardResponseBodies: false
};

function correct(row, body) {
  switch (row.op) {
    case 'read-account':
      return body.id === row.account && body.currency.code === 'USD' &&
        body.status.active === true && body.summary && typeof body.summary.accountBalance === 'number' &&
        body.summary.accountBalance === row.expected_balance;
    case 'deposit':
      return Number(body.savingsId) === row.account && Number(body.resourceId) > 0;
    case 'search':
      return body.status === 1 && Array.isArray(body.data) && body.data.some(x => {
        const id=x.tripId;
        return (typeof id === 'string' ? id : id.type + id.number) === row.trip;
      });
    case 'reserve':
      return body.status === 1 && typeof body.msg === 'string' && body.msg.toLowerCase().includes('success');
  }
}

export default function () {
  const i = exec.scenario.iterationInTest;
  if (i >= fixtures.length) return;
  const row = fixtures[i];
  const headers=Object.assign({},settings.headers,row.headers,{
    traceparent:'00-'+row.trace+'-'+row.id.substring(0,16)+'-01',
    'X-Experiment-Request-Id':row.id
  });
  const start = Date.now();
  if (settings.record_starts) console.log(JSON.stringify({event:'start',id:row.id,index:i,op:row.op,started_ms:start,
    scenario_start_ms:exec.scenario.startTime,planned_offset_ms:i*settings.seconds*1000/fixtures.length}));
  const response=http.request(row.method,settings.base+row.path,
    row.body ? JSON.stringify(row.body) : null, {headers:headers,timeout:settings.deadline+'s',
      redirects:0,tags:{name:row.op}});
  const elapsed=Date.now()-start;
  let valid=false, receipt=null, reason=null;
  try {
    const body=response.json();
    valid=response.status>=200 && response.status<300 && correct(row,body)===true;
    if (!valid) reason=Array.isArray(body.errors) ? body.errors.map(e=>e.userMessageGlobalisationCode || e.parameterName) : String(body.msg || body.error || 'predicate');
    if (row.op==='deposit' && valid) receipt=String(body.resourceId);
  } catch (_) { valid=false; }
  console.log(JSON.stringify({id:row.id,index:i,op:row.op,trace:row.trace,started_ms:start,
    ...(settings.record_starts ? {event:'finish',finished_ms:start+elapsed,timed_out:response.error_code===1050,
      error_code:response.error_code || 0} : {}),
    elapsed_ms:elapsed,status:response.status,ack:valid && elapsed<=settings.deadline*1000,receipt:receipt,reason:reason}));
}
