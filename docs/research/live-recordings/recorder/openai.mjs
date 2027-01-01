import fs from 'fs';import {Conn,Mic,key,sleep,pcm,save} from './lib.mjs';
const MODEL=process.argv[2],RUN=process.argv[3],LIMIT=4;
const P=MODEL.includes('mini')?{ti:.6,tc:.06,to:2.4,ai:10,ac:.3,ao:20}:{ti:4,tc:.4,to:24,ai:32,ac:.4,ao:64};
const SF='spend-openai-'+RUN+'.json';
const total=()=>fs.readdirSync('.').filter(f=>/^spend-openai.*\.json$/.test(f)).reduce((a,f)=>a+JSON.parse(fs.readFileSync(f)).usd,0);
let mine=fs.existsSync(SF)?JSON.parse(fs.readFileSync(SF)).usd:0,spent=total();
const add=u=>{mine+=u;fs.writeFileSync(SF+'.tmp',JSON.stringify({usd:mine}));fs.renameSync(SF+'.tmp',SF);spent=total();if(spent>=LIMIT){console.log('STOP: limit');process.exit(3)}};
if(spent>=LIMIT)process.exit(3);
const log=[],t0=performance.now();process.on('exit',()=>{save(RUN,log);console.log('spent so far $'+spent.toFixed(4))});
setTimeout(()=>{console.log('time limit');process.exit(4)},3*60000);
const tools=[{type:'function',name:'get_weather',description:'Current weather for a city. Slow: takes about ten seconds.',parameters:{type:'object',properties:{city:{type:'string'}},required:['city']}}];
async function connect(name){
 const c=new Conn(name,'wss://api.openai.com/v1/realtime?model='+MODEL,{authorization:'Bearer '+key('openai')},log,t0);
 c.items={};c.active=null;
 c.onmsg=(m)=>{
  if(m.type==='response.output_audio.delta'){const i=c.items[m.item_id]??={first:performance.now(),bytes:0};i.bytes+=Buffer.from(m.delta,'base64').length;c.cur=m.item_id}
  if(m.type==='response.created')c.active=m.response.id;
  if(m.type==='response.done'){c.active=null;const u=m.response.usage;if(u){const i=u.input_token_details??{},o=u.output_token_details??{},k=i.cached_tokens_details??{};
    const at=k.text_tokens??0,aa=k.audio_tokens??0;
    add((((i.text_tokens??0)-at)*P.ti+at*P.tc+((i.audio_tokens??0)-aa)*P.ai+aa*P.ac+(o.text_tokens??(u.output_tokens-(o.audio_tokens??0)))*P.to+(o.audio_tokens??0)*P.ao)/1e6)}
   else add(.1)}                                   // no usage reported: assume a dear one
  if(m.type==='error')console.log(name,'error',m.error.code,m.error.message);
 };
 await c.open;await c.wait(m=>m.type==='session.created',15000,'session.created');
 c.send({type:'session.update',session:{type:'realtime',instructions:'You are a friendly voice assistant. Speak English.',output_modalities:['audio'],max_output_tokens:1500,tools,
  audio:{input:{format:{type:'audio/pcm',rate:24000},turn_detection:{type:'server_vad'},transcription:{model:'gpt-realtime-whisper'}},output:{format:{type:'audio/pcm',rate:24000},voice:'marin'}}}});
 await c.wait(m=>m.type==='session.updated'||m.type==='error',15000,'session.updated');
 c.mic=new Mic(a=>c.send({type:'input_audio_buffer.append',audio:a}),24000);return c}
const played=(c,id)=>Math.round(Math.min(performance.now()-c.items[id].first,c.items[id].bytes/48));
const done=(c,ms=60000)=>c.wait(m=>m.type==='response.done',ms,'response.done');
const audio=(c,ms=20000)=>c.wait(m=>m.type==='response.output_audio.delta',ms,'first audio');
async function drain(c){const i=c.items[c.cur];if(i){const left=i.bytes/48-(performance.now()-i.first);if(left>0)await sleep(Math.min(left,25000))}}
async function interrupt(c){await audio(c);await sleep(4000);c.note('person starts talking over the reply');const s=c.wait(m=>m.type==='input_audio_buffer.speech_started',8000,'speech_started');
 const d=c.wait(m=>m.type==='response.done',60000,'done after interrupt');
 c.mic.say(pcm('stop'));await s;const id=c.cur;c.note({stopped_playback:id,played_ms:played(c,id),received_ms:Math.round(c.items[id].bytes/48)});
 c.send({type:'conversation.item.truncate',item_id:id,content_index:0,audio_end_ms:played(c,id)});
 await c.wait(m=>m.type==='conversation.item.truncated'||m.type==='error',5000,'truncated');await d}
const S={
 async talk(){const c=await connect('a');c.note('ordinary exchange');let d=done(c);await c.mic.say(pcm('hello'));await d;await drain(c);
  c.note('long reply, interrupted');await Promise.all([c.mic.say(pcm('story')),interrupt(c)]);await done(c,20000);await drain(c);
  c.note('truncate past the end');c.send({type:'conversation.item.truncate',item_id:c.cur,content_index:0,audio_end_ms:9999999});await sleep(1500);
  c.note('cancel with nothing running');c.send({type:'response.cancel'});await sleep(1500);
  c.note('two replies collide, then cancel');const a=audio(c);c.send({type:'response.create',response:{instructions:'Tell a long story about a whale.'}});await a;
  c.send({type:'response.create'});await sleep(1500);d=c.active?done(c):null;c.send({type:'response.cancel'});await d;await sleep(2000);c.mic.stop();c.ws.close(1000);await sleep(1000)},
 async tool(){const c=await connect('a');c.note('slow function');
  const fc=c.wait(m=>m.type==='response.function_call_arguments.done',40000,'function call');await c.mic.say(pcm('weather'));const f=await fc;if(!f){c.ws.close();return}
  if(c.active)await done(c);
  c.note('function is running; the person keeps talking');c.send({type:'response.create',response:{instructions:'While the tool is still running, tell the person about the history of Paris at length. Do not call a tool.',tool_choice:'none'}});
  await audio(c);await sleep(1500);c.note('result arrives while the model talks');
  c.send({type:'conversation.item.create',item:{type:'function_call_output',call_id:f.call_id,output:'{"temp_c":11,"sky":"light rain"}'}});c.send({type:'response.create'});await sleep(1000);
  if(c.active)await done(c);await drain(c);c.note('ask for the reply again, now idle');let d=done(c);c.send({type:'response.create'});await d;await drain(c);
  c.mic.stop();c.ws.close(1000);await sleep(1000)},
 async drop(){let c=await connect('a');let d=done(c);await c.mic.say(pcm('hello'));await d;await drain(c);
  c.note('connection dropped in the middle of a reply');const a=audio(c);c.mic.say(pcm('story'));await a;await sleep(2000);c.mic.stop();c.ws.close();await sleep(1500);
  c=await connect('b');c.note('new connection: starts empty, history rebuilt as text');
  for(const [role,type,text] of [['user','input_text','What is the capital of France, and what is one nice thing to see there?'],['assistant','output_text','Paris. Go and see the Eiffel Tower.']])c.send({type:'conversation.item.create',item:{type:'message',role,content:[{type,text}]}});
  await sleep(1000);d=done(c);await c.mic.say(pcm('first'));await d;await drain(c);c.mic.stop();c.ws.close(1000);await sleep(1000)}};
await S[RUN.split('-').pop()]();process.exit(0);
