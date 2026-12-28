"""Run Desktop Live behavior against its public gateway and provider boundaries."""

from pathlib import Path
from subprocess import run

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const crypto = require('crypto').webcrypto;
const context = vm.createContext({console, DOMException, AbortController, TextEncoder,
  window:{crypto,setTimeout,clearTimeout}, Date});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), context);
const clone = value => JSON.parse(JSON.stringify(value));
const tick = () => new Promise(resolve => setImmediate(resolve));
const owner = {connectionId:'conn',profile:'work',sessionId:'runtime',storedSessionId:'stored'};
const capability = {version:1,append:true,passive_only:true,
  origin_adoption:false,fenced_submit:true,
  session_id:'stored',target_session_id:'stored',store_id:'store',actor_scope:'actor',
  conversation_generation:2,max_messages:2,max_bytes:65536};
const rpc = [], entries = new Map(), saved = [], errors = [], sent = [], transcripts = [];
let currentOwner = {...owner}, legacy = false, busy = false, generation = 2;
let history = [{role:'user',content:'Earlier request',row_id:1},
  {role:'assistant',content:'Earlier answer',row_id:2}];
let receiptOverride = null, appendOverride = null, stock = false;
const gateway = {async request(method, params) {
  rpc.push({method,params:clone(params)});
  if(method === 'session.title') return {session_key:'stored'};
  if(method === 'session.list') {
    if(legacy) throw Object.assign(
      new Error('invalid params for session.list: scope: extra'), {code:4000});
    return {scope:'stored',sessions:[]};
  }
  if(method === 'session.history') return {messages:clone(history)};
  if(method === 'session.resume') return {session_id:'runtime',session_key:'stored',running:busy};
  if(method === 'session.dialogue.capabilities' && stock) throw new Error('Unknown method');
  if(method === 'session.dialogue.capabilities')
    return {...capability,conversation_generation:generation};
  if(method === 'session.dialogue.append') {
    if(appendOverride) return appendOverride(params);
    saved.push(clone(params)); history.push(...params.messages);
    return {status:'saved',session_id:'stored',target_session_id:'stored',
      event_id:params.event_id,source_session_id:params.source_session_id,
      store_id:params.store_id,actor_scope:params.actor_scope,
      conversation_generation:params.conversation_generation,message_ids:params.messages.map((_,i)=>10+i),revision:1};
  }
  if(method === 'prompt.submit') {
    if(stock) assert(!('voice_binding' in params));
    else {
      assert.equal(params.voice_binding?.conversation_generation,2);
      assert.equal(params.voice_binding?.session_id,'stored');
    }
    if(receiptOverride) return receiptOverride(params);
    return legacy ? {status:'streaming',user_row_id:3}
      : {status:'queued',admission_id:'admit',ref:{session_id:'runtime'}};
  }
  if(method === 'prompt.receipt') {
    assert.equal(params.profile,'work','authority routes the captured profile before validation');
    return {status:'terminal',outcome:'completed',admission_id:'admit',
      ref:{session_id:'runtime'},result:{final_response:'Verified Hermes result'}};
  }
  throw Error('Unexpected RPC: '+method);
}};
let activeGateway = gateway;
const lifetime = new AbortController();
const controls = context.createDesktopLiveControls({host:{getGateway:()=>activeGateway},scope:owner,
  assertOwner:()=>({...currentOwner}),lifetimeSignal:()=>lifetime.signal,
  storage:{async get(key, fallback) {return clone(entries.has(key)?entries.get(key):fallback);},
    async set(key, value) {entries.set(key,clone(value));}},
  fetchJSON:async () => ({ok:true,sdp:'v=0\r\nanswer',providerSessionId:'rtc_fixture'})});
const createSession = () => controls.createLiveSession({status:{desktopLive:{supported:true},
  voiceMode:'live',model:'gpt-live-1.2-codex',voice:'verse'},signal:lifetime.signal});
class Base {
  constructor(session, cb) {this.session=session;this.cb=cb;this.closed=false;}
  send(event) {if(!this.closed) sent.push(clone(event));}
  stop() {this.closed=true;}
  handleError() {errors.push('provider error');}
}
const makeTransport = session => new (context.createDesktopLiveTransport(Base,controls))(
  session,{onTranscript:(...args)=>transcripts.push(args),onStatus:()=>{},onError:text=>errors.push(text)});
const event = (transport,value) => transport.handleEvent(JSON.stringify(value));
const turn = (transport,id,role,text,done=true) => event(transport,{
  type:done?'turn.done':'turn.created',
  turn:{id,role,transcript:text,start_ms:0,end_ms:1000}});
const delegation = (transport,id,userId) => event(transport,{type:'delegation.created',
  item:{id,type:'delegation',target:'client',user_bidi_turn_id:userId,
    content:'Generated paraphrase'}});
const started = transport => event(transport,{type:'session.started',session:{id:'live-session'}});
const batch = (id='event-1') => ({event_id:id,source_session_id:'previous-live',
  messages:[{role:'user',content:'Unsaved voice question'},
    {role:'assistant',content:'Unsaved voice answer'}]});
"""


def run_node(script):
    result = run(
        ["node", "-e", HARNESS + "\n(async()=>{\n" + script
         + "\n})().catch(error=>{console.error(error);process.exitCode=1;});",
         str(ROOT / "ui/desktop-live.js")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_stock_gateway_no_dialogue_extension_uses_one_verified_turn():
    run_node(r"""
stock=true;
const session=await createSession(), transport=makeTransport(session);
assert.equal(session.dialogue.available,false);
started(transport);
turn(transport,'u1','user','Check the build',false);
delegation(transport,'d1','u1');
turn(transport,'u1','user','Check the build number');await tick();
delegation(transport,'d1','u1');await tick();
const writes=rpc.filter(row=>row.method==='prompt.submit');
assert.equal(writes.length,1);
assert.equal(writes[0].params.text,'Check the build number');
assert.equal(writes[0].params.session_id,owner.sessionId);
assert.equal(writes[0].params.profile,owner.profile);
assert.equal(writes[0].params.surface,'voice-live');
assert(sent.some(row=>row.type==='delegation.context.append' &&
  row.content[0].text==='Verified Hermes result'));
transport.stop();await transport.dialogueStage;
assert.equal(saved.length,0);assert.equal(entries.size,0);
""")


def test_spoken_request_uses_exact_final_user_turn_once():
    run_node(r"""
const transport=makeTransport(await createSession()); started(transport);
turn(transport,'u1','user','What is',false);
delegation(transport,'d1','u1'); await tick();
assert.equal(rpc.filter(row=>row.method==='prompt.submit').length,0);
turn(transport,'u1','user','What is the working directory?'); await tick();
delegation(transport,'d1','u1'); delegation(transport,'d2','u1'); await tick();
const submits=rpc.filter(row=>row.method==='prompt.submit');
assert.equal(submits.length,1);
assert.equal(submits[0].params.text,'What is the working directory?');
assert(sent.some(row=>row.type==='delegation.context.append' &&
  row.content[0].text==='Verified Hermes result'));
transport.stop(); await transport.dialogueStage;
assert.equal(saved.length,0); // prompt.submit owns the delegated user's history.
""")


def test_reconnect_reconciles_history_before_building_provider_context():
    run_node(r"""
const first=await createSession();
await controls.updateLiveOutbox(first.desktopBinding,[batch()]);
const next=await createSession();
assert.equal(saved.length,1);
assert.equal(next.history.at(-1).content,'Unsaved voice answer');
assert.equal((await controls.loadLiveOutbox(next.desktopBinding)).length,0);
""")


def test_stop_saves_final_dialogue_once_and_never_partial_text():
    run_node(r"""
const transport=makeTransport(await createSession()); started(transport);
turn(transport,'u1','user','Hello');turn(transport,'a1','assistant','Hi there');
turn(transport,'u2','user','Half a',false);
await transport.dialogueStage;
transport.stop();await transport.dialogueStage;
await tick();
assert.equal(saved.length,1);
assert.deepEqual(saved[0].messages,
  [{role:'user',content:'Hello'},{role:'assistant',content:'Hi there'}]);
assert.equal((await controls.loadLiveOutbox(transport.session.desktopBinding)).length,0);
""")


def test_busy_append_keeps_durable_event_for_exact_retry():
    run_node(r"""
const transport=makeTransport(await createSession()); started(transport);
appendOverride=()=>{throw Object.assign(Error('busy'),{data:{reason:'session_busy'}});};
turn(transport,'u1','user','Hello');turn(transport,'a1','assistant','Hi');transport.stop();
await transport.dialogueStage;
const pending=await controls.loadLiveOutbox(transport.session.desktopBinding);
assert.equal(pending.length,1);
appendOverride=null;const next=await createSession();
assert.equal(saved.length,1);assert.equal(saved[0].event_id,pending[0].event_id);
assert.equal((await controls.loadLiveOutbox(next.desktopBinding)).length,0);
""")


def test_uncertain_submission_is_not_replayed_or_passively_duplicated():
    run_node(r"""
receiptOverride=()=>{throw Error('connection lost after send');};
const transport=makeTransport(await createSession());started(transport);
turn(transport,'u1','user','Run a task');delegation(transport,'d1','u1');await tick();
transport.stop();await transport.dialogueStage;
assert.equal(rpc.filter(row=>row.method==='prompt.submit').length,1);
assert.equal(saved.length,0);
const pending=await controls.loadLiveOutbox(transport.session.desktopBinding);
assert.equal(pending[0].blocked,'origin_uncertain');
const reconnected=await createSession();
assert.equal(reconnected.dialogue.pendingRequests,1);
assert.equal((await controls.loadLiveOutbox(reconnected.desktopBinding)).length,1);
assert.equal(rpc.filter(row=>row.method==='prompt.submit').length,1);
""")


def test_owner_identity_compares_fields_and_refuses_profile_switch():
    run_node(r"""
const session=await createSession();
currentOwner={profile:'work',storedSessionId:'stored',sessionId:'runtime',connectionId:'conn'};
const accepted=await controls.beginLiveRequest({id:'one',text:'Request',
  binding:session.desktopBinding});
assert.equal(accepted.status,'accepted');
currentOwner={...owner,profile:'other'};
await assert.rejects(controls.beginLiveRequest({id:'two',text:'Request',
  binding:session.desktopBinding}),/cancel/i);
assert.equal(rpc.filter(row=>row.method==='prompt.submit').length,1);
""")


def test_legacy_result_refuses_to_attribute_a_later_user_turn():
    run_node(r"""
legacy=true;const session=await createSession();
const handle=await controls.beginLiveRequest({id:'one',text:'Original',
  binding:session.desktopBinding});
history=[{role:'user',row_id:3,text:'Original'},{role:'assistant',text:'First answer'},
  {role:'user',row_id:5,text:'Other input'},{role:'assistant',text:'Unrelated answer'}];
assert.equal((await controls.pollLiveRequest(handle)).status,'uncertain');
""")


def test_wrong_append_receipt_never_discards_the_pending_transcript():
    run_node(r"""
const session=await createSession();
await controls.updateLiveOutbox(session.desktopBinding,[batch()]);
appendOverride=params=>({status:'saved',...params,session_id:'different',message_ids:[1,2]});
await assert.rejects(createSession(),/pending|receipt/i);
assert.equal((await controls.loadLiveOutbox(session.desktopBinding)).length,1);
""")


def test_concurrent_outbox_writes_preserve_other_calls_and_ack_only_one_event():
    run_node(r"""
const {desktopBinding:binding}=await createSession();
await Promise.all([controls.updateLiveOutbox(binding,[batch('one')]),
  controls.updateLiveOutbox(binding,[batch('two')])]);
await controls.updateLiveOutbox(binding,[],'one');
assert.deepEqual((await controls.loadLiveOutbox(binding)).map(row=>row.event_id),['two']);
""")


def test_reset_keeps_old_outbox_isolated_and_refuses_old_call_submission():
    run_node(r"""
const first=await createSession();await controls.updateLiveOutbox(first.desktopBinding,[batch()]);
generation=3;
await assert.rejects(controls.beginLiveRequest({id:'stale',text:'Old-context request',
  binding:first.desktopBinding}),/reset|replaced/);
const second=await createSession();
assert.equal((await controls.loadLiveOutbox(second.desktopBinding)).length,0);
assert.equal((await controls.loadLiveOutbox(first.desktopBinding)).length,1);
assert.equal(saved.length,0);assert(!rpc.some(row=>row.method==='prompt.submit'));
""")


def test_unknown_delegation_origin_never_becomes_a_task():
    run_node(r"""
const transport=makeTransport(await createSession());started(transport);
turn(transport,'other','user','Unrelated words');delegation(transport,'d1','missing');await tick();
assert(!rpc.some(row=>row.method==='prompt.submit'));
assert(sent.some(row=>row.type==='delegation.context.append' &&
  /could not be linked/.test(row.content[0].text)));
transport.stop();await transport.dialogueStage;
""")


def test_final_dialogue_is_durable_without_waiting_for_stop_or_next_utterance():
    run_node(r"""
const transport=makeTransport(await createSession());started(transport);
turn(transport,'u1','user','Hello');turn(transport,'a1','assistant','Hi');
await transport.dialogueStage;
await tick();
assert.equal(saved.length,1);assert.equal(transport.closed,false);
turn(transport,'a1','assistant','Hi');await transport.dialogueStage;
assert.equal(saved.length,1);transport.stop();await transport.dialogueStage;
""")


def test_prior_dialogue_is_saved_before_the_next_delegated_request():
    run_node(r"""
const transport=makeTransport(await createSession());started(transport);
turn(transport,'u1','user','Hello');turn(transport,'a1','assistant','Hi');
turn(transport,'u2','user','Please run a task',false);delegation(transport,'d1','u2');
turn(transport,'u2','user','Please run a task');await tick();
const appendAt=rpc.findIndex(row=>row.method==='session.dialogue.append');
const submitAt=rpc.findIndex(row=>row.method==='prompt.submit');
assert(appendAt>=0);assert(submitAt>appendAt);
transport.stop();await transport.dialogueStage;
""")


def test_stop_during_submit_preserves_unknown_delivery_without_second_write():
    run_node(r"""
let finish;receiptOverride=()=>new Promise(resolve=>{finish=resolve;});
const transport=makeTransport(await createSession());started(transport);
turn(transport,'u1','user','Run once');delegation(transport,'d1','u1');await tick();
assert.equal(typeof finish,'function');transport.stop();
finish({status:'queued',admission_id:'admit',ref:{session_id:'runtime'}});
await tick();await transport.dialogueStage;
assert.equal(saved.length,0);
const pending=await controls.loadLiveOutbox(transport.session.desktopBinding);
assert.equal(pending[0].blocked,'origin_uncertain');
assert.equal(rpc.filter(row=>row.method==='prompt.submit').length,1);
""")


def test_navigation_stages_final_speech_locally_without_writing_to_the_new_chat():
    run_node(r"""
const transport=makeTransport(await createSession());started(transport);
turn(transport,'u1','user','Final unanswered request');
lifetime.abort();currentOwner={...owner,sessionId:'another',storedSessionId:'another'};
transport.stop();await transport.dialogueStage;
assert.equal(saved.length,0);
const pending=await controls.loadLiveOutbox(transport.session.desktopBinding);
assert.equal(pending.length,1);
assert.equal(pending[0].messages[0].content,'Final unanswered request');
""")


def test_preflight_failure_never_marks_a_request_as_dispatched():
    run_node(r"""
const transport=makeTransport(await createSession());started(transport);
generation=3;
turn(transport,'u1','user','Do a task');delegation(transport,'d1','u1');await tick();
transport.stop();await transport.dialogueStage;
assert(!rpc.some(row=>row.method==='prompt.submit'));
const records=[...entries.values()].flat();
assert(!records.some(row=>row.blocked));
""")


def test_legacy_task_result_ignores_a_later_passive_voice_paraphrase():
    run_node(r"""
legacy=true;const session=await createSession();
const handle=await controls.beginLiveRequest({id:'one',text:'Original',
  binding:session.desktopBinding});
history=[{role:'user',row_id:3,text:'Original'},{role:'assistant',text:'Actual Hermes result'},
  {role:'user',text:'Small talk',display_metadata:{external_dialogue:{source:'external_voice'}}},
  {role:'assistant',text:'Voice-only paraphrase',
    display_metadata:{external_dialogue:{source:'external_voice'}}}];
const result=await controls.pollLiveRequest(handle);
assert.equal(result.status,'done');assert.equal(result.text,'Actual Hermes result');
""")


def test_stalled_remote_append_does_not_block_durable_staging_of_final_speech():
    run_node(r"""
let release;appendOverride=()=>new Promise(resolve=>{release=resolve;});
const transport=makeTransport(await createSession());started(transport);
turn(transport,'u1','user','First');turn(transport,'a1','assistant','First reply');
await tick();assert.equal(typeof release,'function');
turn(transport,'u2','user','Second');turn(transport,'a2','assistant','Second reply');
transport.stop();await transport.dialogueStage;
const pending=await controls.loadLiveOutbox(transport.session.desktopBinding);
assert.equal(pending.length,2);assert.equal(pending[1].messages[0].content,'Second');
release({status:'uncertain'});await tick();
""")


def test_live_session_uses_validated_negotiation_identity_when_started_omits_it():
    run_node(r"""
const session=await createSession();await controls.negotiateLive('v=0',session);
const transport=makeTransport(session);
event(transport,{type:'session.started',session:{}});
assert.equal(transport.sourceSession,'rtc_fixture');assert.equal(transport.closed,false);
transport.stop();await transport.dialogueStage;
""")


def test_fenced_busy_refusal_is_safe_to_retry_without_marking_unknown_delivery():
    run_node(r"""
const session=await createSession();
receiptOverride=()=>{throw Object.assign(Error('busy'),{data:{reason:'session_busy'}});};
const result=await controls.beginLiveRequest({id:'one',text:'Wait',binding:session.desktopBinding});
assert.equal(result.status,'busy');
receiptOverride=()=>{throw Object.assign(Error('reset'),{data:{reason:'stale_conversation'}});};
const stale=await controls.beginLiveRequest({id:'two',text:'Stale',binding:session.desktopBinding});
assert.equal(stale.status,'refused');
""")
