// node clean.mjs <raw.jsonl> <clean.jsonl>: sound becomes its byte count, ids are renumbered, account details go.
import fs from 'fs';const [,,src,dst]=process.argv;const B=s=>Buffer.from(s,'base64').length;const ids={};
const num=(x,k)=>ids[x]??=`${k}_${(ids['#'+k]=(ids['#'+k]??0)+1)}`;
const id=s=>s.replace(/\b(event|item|resp|conv|sess|call|msg|fc)_[A-Za-z0-9]{8,}/g,num);
const out=[];for(const l of fs.readFileSync(src,'utf8').trim().split('\n')){const r=JSON.parse(l),m=r.msg;
 if(m?.type==='response.output_audio.delta')m.delta={audio_bytes:B(m.delta)};if(m?.type==='input_audio_buffer.append')m.audio={audio_bytes:B(m.audio)};
 if(m?.type==='rate_limits.updated')m.rate_limits='<removed>';if(m&&typeof m==='object')delete m.obfuscation;
 const a=m?.realtimeInput?.audio;if(a)a.data={audio_bytes:B(a.data)};
 for(const p of m?.serverContent?.modelTurn?.parts??[]){if(p.inlineData)p.inlineData.data={audio_bytes:B(p.inlineData.data)};if(p.thoughtSignature)p.thoughtSignature='<removed>'}
 const u=m?.sessionResumptionUpdate;if(u?.newHandle)u.newHandle=num(u.newHandle,'handle');
 const h=m?.setup?.sessionResumption;if(h?.handle)h.handle=num(h.handle,'handle');
 out.push(id(JSON.stringify(r)))}
fs.writeFileSync(dst,out.join('\n')+'\n');
