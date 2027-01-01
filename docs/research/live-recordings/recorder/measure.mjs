// node measure.mjs <clean.jsonl>: how fast each reply's sound arrived, and its usage.
import fs from 'fs';const L=fs.readFileSync(process.argv[2],'utf8').trim().split('\n').map(JSON.parse);let g=null;const R=[];
for(const r of L){const m=r.msg;if(r.dir!=='in')continue;let b=0,k;if(m.type==='response.output_audio.delta'){b=m.delta.audio_bytes;k=m.response_id+'/'+m.item_id}
 for(const p of m.serverContent?.modelTurn?.parts??[])if(p.inlineData){b+=p.inlineData.data.audio_bytes;k=r.conn}
 if(b){if(!g||g.k!==k){g={k,a:r.t,z:r.t,b:0,first:null};R.push(g)}g.b+=b/48;g.z=r.t;g.lead=Math.max(g.lead??0,g.b-(r.t-g.a))}
 if(m.serverContent?.turnComplete)g=null}
for(const g of R)console.log(g.k,`from ${g.a}, ${Math.round(g.b)} ms of sound in ${g.z-g.a} ms, x${(g.b/(g.z-g.a||1)).toFixed(1)}, furthest ahead ${Math.round(g.lead)} ms`);
