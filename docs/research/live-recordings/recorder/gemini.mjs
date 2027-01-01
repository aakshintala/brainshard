import fs from 'fs';import {Conn,Mic,key,sleep,pcm,to16k,save} from './lib.mjs';
const MODEL=process.argv[2],RUN=process.argv[3],LIMIT=4;const SF='spend-gemini-'+RUN+'.json';
const total=()=>fs.readdirSync('.').filter(f=>/^spend-gemini.*\.json$/.test(f)).reduce((a,f)=>a+JSON.parse(fs.readFileSync(f)).usd,0);
let mine=fs.existsSync(SF)?JSON.parse(fs.readFileSync(SF)).usd:0;if(total()>=LIMIT)process.exit(3);
// Listed price per minute of sound, doubled to leave room for text tokens.
const add=u=>{mine+=2*u;fs.writeFileSync(SF+'.tmp',JSON.stringify({usd:mine}));fs.renameSync(SF+'.tmp',SF);if(total()>=LIMIT){console.log('STOP: limit');process.exit(3)}};
const log=[],t0=performance.now();process.on('exit',()=>{save(RUN,log);console.log('spent at most $'+mine.toFixed(4))});
setTimeout(()=>{console.log('time limit');process.exit(4)},100000);
const S=RUN.replace(/^[^-]*-/,'');let handle=null;const say=n=>to16k(pcm(n));
const sc=m=>m.serverContent??{};const parts=m=>sc(m).modelTurn?.parts??[];const isAudio=m=>parts(m).some(p=>p.inlineData);
async function connect(name,h){const c=new Conn(name,'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent',{'x-goog-api-key':key('gemini')},log,t0);
 c.first=0;c.ms=0;c.onmsg=m=>{for(const p of parts(m))if(p.inlineData){const x=Buffer.from(p.inlineData.data,'base64').length/48;if(!c.first||performance.now()>c.first+c.ms){c.first=performance.now();c.ms=0}c.ms+=x;add(x/60000*.018)}
  if(m.sessionResumptionUpdate?.newHandle)handle=m.sessionResumptionUpdate.newHandle;if(sc(m).interrupted){c.note({stopped_playback:true,played_ms:Math.round(Math.min(performance.now()-c.first,c.ms)),received_ms:Math.round(c.ms)});c.first=0;c.ms=0}};
 await c.open;const fn={name:'get_weather',description:'Current weather for a city. Slow: takes about ten seconds.',parameters:{type:'OBJECT',properties:{city:{type:'STRING'}},required:['city']}};
 if(S==='toolblock')fn.behavior='BLOCKING';else if(S.startsWith('tool'))fn.behavior='NON_BLOCKING';
 c.send({setup:{model:'models/'+MODEL,generationConfig:{responseModalities:['AUDIO']},systemInstruction:{parts:[{text:'You are a friendly voice assistant. Speak English.'}]},tools:[{functionDeclarations:[fn]}],inputAudioTranscription:{},outputAudioTranscription:{},sessionResumption:h?{handle:h}:{}}});
 if(!await c.wait(m=>m.setupComplete,15000,'setupComplete'))throw new Error('no setupComplete');
 c.mic=new Mic(a=>{add(.1/60*.005);c.send({realtimeInput:{audio:{data:a,mimeType:'audio/pcm;rate=16000'}}})},16000);return c}
const audio=(c,ms=20000)=>c.wait(isAudio,ms,'first audio');const turn=(c,ms=45000)=>c.wait(m=>sc(m).turnComplete,ms,'turnComplete');
const end=async c=>{c.mic.stop();c.ws.close(1000);await sleep(800)};
try{const c=await connect('a');
if(S==='talk'){c.note('ordinary exchange');let t=turn(c);await c.mic.say(say('hello'));await t;await sleep(1500);
 c.note('long reply, interrupted');let a=audio(c);await c.mic.say(say('story'));await a;await sleep(4000);c.note('person starts talking over the reply');t=c.wait(m=>sc(m).interrupted,10000,'interrupted');await c.mic.say(say('stop'));await t;await turn(c);await sleep(3000);await end(c)}
else if(S==='text'||S==='context'){const a=audio(c);await c.mic.say(say('story'));await a;await sleep(4000);
 c.note(S==='text'?'realtimeInput.text while the model talks':'clientContent with turnComplete false while the model talks');
 c.send(S==='text'?{realtimeInput:{text:'The score is now 3 to 2.'}}:{clientContent:{turns:[{role:'user',parts:[{text:'The score is now 3 to 2.'}]}],turnComplete:false}});
 await c.wait(m=>sc(m).interrupted,12000,'interrupted');await sleep(6000);await end(c)}
else if(S.startsWith('tooltalk')){const f=c.wait(m=>m.toolCall,30000,'toolCall');await c.mic.say(say('weather'));const m=await f;if(m){const fc=m.toolCall.functionCalls[0];await sleep(1500);const a=audio(c);c.note('person asks for something else while the function runs');await c.mic.say(say('story'));await a;await sleep(3000);c.note('result arrives while the model talks');c.send({toolResponse:{functionResponses:[{id:fc.id,name:fc.name,response:{temp_c:11,sky:'light rain'},scheduling:{tooltalkidle:'WHEN_IDLE',tooltalkint:'INTERRUPT',tooltalksilent:'SILENT'}[S]}]}});await sleep(S==='tooltalkidle'?50000:15000);if(S==='tooltalksilent')await c.wait(m=>sc(m).generationComplete,20000,'end of story')}await end(c)}
else if(S.startsWith('tool')){const f=c.wait(m=>m.toolCall,30000,'toolCall');await c.mic.say(say('weather'));const m=await f;if(m){const fc=m.toolCall.functionCalls[0];
  await sleep(4000);if(S==='toolblock'){c.note('person talks while a blocking function runs');await c.mic.say(say('stop'))}await sleep(S==='toolblock'?4000:6000);
  c.note('result arrives');c.send({toolResponse:{functionResponses:[{id:fc.id,name:fc.name,response:{temp_c:11,sky:'light rain'},...(S==='toolblock'?{}:{scheduling:{toolidle:'WHEN_IDLE',toolint:'INTERRUPT',toolsilent:'SILENT'}[S]})}]}});
  await sleep(20000)}await end(c)}
else if(S.startsWith('drop')){let t=turn(c);await c.mic.say(say('hello'));await t;await sleep(2000);const a=audio(c);await c.mic.say(say('story'));await a;await sleep(3000);c.note('connection dropped in the middle of a reply');c.mic.stop();c.ws.close();await sleep(1500);
 const d=await connect('b',handle);d.note('resumed with the last handle');await sleep(S==='dropwait'?15000:0);await d.mic.say(say('first'));await d.wait(m=>sc(m).turnComplete,30000,'answer');await sleep(500);await end(d)}
}catch(e){console.log('failed',e.message)}process.exit(0);
