import fs from 'fs';
export const key=k=>fs.readFileSync(process.env.HOME+'/live-keys/'+k,'utf8').trim();
export const sleep=ms=>new Promise(r=>setTimeout(r,ms));
export const pcm=n=>fs.readFileSync(`say/${n}.pcm`);           // 24 kHz s16le mono
export function to16k(b){const s=new Int16Array(b.buffer.slice(b.byteOffset,b.byteOffset+(b.length&~1)));const n=Math.floor(s.length*2/3),o=new Int16Array(n);
 for(let i=0;i<n;i++){const x=i*1.5,j=Math.floor(x),f=x-j;o[i]=s[j]*(1-f)+(s[j+1]??s[j])*f}return Buffer.from(o.buffer)}
// One recorded connection. Every message both ways is logged with ms since start; mic chunks too.
export class Conn{
 constructor(name,url,headers,log,t0){this.name=name;this.log=log;this.t0=t0;this.got=[];this.waiters=[];this.closed=false;
  this.ws=new WebSocket(url,{headers});this.ws.binaryType='arraybuffer';
  this.open=new Promise((r,j)=>{this.ws.onopen=()=>{this.w('open',null);r()};this.ws.onerror=e=>{this.w('error',{message:String(e.message||e.error?.message||'error')});j(new Error('ws error '+(e.message||'')))}});
  this.ws.onmessage=e=>{const t=typeof e.data==='string'?e.data:Buffer.from(e.data).toString('utf8');let m;try{m=JSON.parse(t)}catch{m={unparsed:t.length}}
   const r=this.w('in',m);this.got.push(r);this.onmsg?.(m,r);for(const q of [...this.waiters])if(q.p(m)){this.waiters.splice(this.waiters.indexOf(q),1);q.r(m)}};
  this.ws.onclose=e=>{this.closed=true;this.w('close',{code:e.code,reason:e.reason});for(const q of this.waiters.splice(0))q.r(null)}}
 w(dir,msg){const r={t:Math.round(performance.now()-this.t0),conn:this.name,dir,msg};this.log.push(r);return r}
 send(m){if(this.closed||this.ws.readyState!==1)return;this.w('out',m);this.ws.send(JSON.stringify(m))}
 wait(p,ms=30000,what=''){if(this.closed)return Promise.resolve(null);return new Promise(r=>{const q={p,r:x=>{clearTimeout(h);r(x)}};const h=setTimeout(()=>{this.waiters.splice(this.waiters.indexOf(q),1);this.w('note',{timeout:what||String(p)});r(null)},ms);this.waiters.push(q)})}
 note(s){this.w('note',s)}
}
// A microphone that never stops: 100 ms chunks, silence unless something is queued.
export class Mic{constructor(send,rate){this.q=Buffer.alloc(0);this.n=rate/10*2;this.send=send;this.h=setInterval(()=>{let c=this.q.subarray(0,this.n);this.q=this.q.subarray(c.length);if(c.length<this.n)c=Buffer.concat([c,Buffer.alloc(this.n-c.length)]);this.send(c.toString('base64'));if(!this.q.length&&this.done){const d=this.done;this.done=null;d()}},100)}
 say(b){this.q=Buffer.concat([this.q,b]);return new Promise(r=>this.done=r)}
 stop(){clearInterval(this.h)}}
export function save(name,log){fs.writeFileSync(`raw/${name}.jsonl`,log.map(r=>JSON.stringify(r)).join('\n')+'\n',{mode:0o600})}
