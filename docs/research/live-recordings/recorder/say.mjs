import fs from 'fs';import {key,sleep} from './lib.mjs';
const L={hello:'Hi there. What is the capital of France, and what is one nice thing to see there?',story:'Please tell me a long story about a lighthouse keeper and a whale.',stop:'Wait, stop. How old is the keeper?',
weather:'Please check the weather in Paris with your tool. While that runs, tell me about the history of the city.',first:'Thanks. What was the very first thing I asked you about?'};
for(const [n,t] of Object.entries(L)){ if(fs.existsSync(`say/${n}.pcm`))continue;
 for(const m of ['gemini-3.8-flash-lite-tts','gemini-3.8-flash-tts','gemini-3.1-flash-tts-preview','gemini-2.5-flash-preview-tts']){
 const r=await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${m}:generateContent`,{method:'POST',headers:{'x-goog-api-key':key('gemini'),'content-type':'application/json'},body:JSON.stringify({contents:[{parts:[{text:t}]}],generationConfig:{responseModalities:['AUDIO'],speechConfig:{voiceConfig:{prebuiltVoiceConfig:{voiceName:'Kore'}}}}})});
 const j=await r.json();const d=j.candidates?.[0]?.content?.parts?.find(p=>p.inlineData)?.inlineData;
 console.log(n,m,r.status,d?.mimeType,d?Buffer.from(d.data,'base64').length/48000+'s':(j.error?.message||JSON.stringify(j)).slice(0,200));
 if(d){fs.writeFileSync(`say/${n}.pcm`,Buffer.from(d.data,'base64'));break}} await sleep(3000)}
