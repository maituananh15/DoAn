const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const sandbox={window:{},Math,Float32Array,performance,setInterval,clearInterval,setTimeout,clearTimeout};
vm.runInNewContext(fs.readFileSync(require('node:path').join(__dirname,'../pc_ai_ui/voice_mode.js'),'utf8'),sandbox);
const {UtteranceDetector}=sandbox.window.EmilyVoice;
const silence=new Float32Array(1600),speech=new Float32Array(1600).fill(.1);
const vad=new UtteranceDetector(16000,30);
for(let i=0;i<50;i++)assert.equal(vad.push(silence),null);
for(let i=0;i<6;i++)assert.equal(vad.push(speech),null);
for(let i=0;i<6;i++)assert.equal(vad.push(silence),null);
const result=vad.push(silence);assert(result);assert(result.length>6000);assert.equal(vad.active,false);
const capped=new UtteranceDetector(16000,4);let bounded;
for(let i=0;i<50;i++){const out=capped.push(speech);if(out){bounded=out;break}}
assert(bounded);assert(bounded.length<=64000);
const noise=new UtteranceDetector(16000,30);assert.equal(noise.push(speech),null);
for(let i=0;i<7;i++)assert.equal(noise.push(silence),null,'click ngắn không thành lời nói');
console.log('Emily VAD: silence, phrase end, duration bound, noise rejection PASS');
(async()=>{
 const {Conversation}=sandbox.window.EmilyVoice;
 let events=[],recognizeCount=0,replies=0,spoken=0,resolveRecognition;
 const c=new Conversation({state:(state)=>events.push(state),recognize:()=>{recognizeCount++;return new Promise(resolve=>resolveRecognition=resolve)},transcript:()=>{},say:async()=>{spoken++;return true},reply:async()=>{replies++;return true},stopAudio:async()=>{},error:error=>{throw error}});
 c.id=1;c.state='wake';
 const handling=c.handle(new Float32Array(16000),16000,true,1);
 c.pending.add(handling);
 const stopping=c.stop();
 resolveRecognition({detected:true,text:'Hi Emily'});
 await Promise.all([handling,stopping]);
 assert.equal(spoken,0,'không chào muộn sau khi tắt mic');assert.equal(c.state,'off');
 c.id=3;c.state='wake';
 c.h.recognize=async()=>({detected:false,text:'bảo hiểm'});
 await c.handle(new Float32Array(16000),16000,true,3);
 assert.equal(c.state,'wake');assert.equal(spoken,0);assert.equal(replies,0,'câu không gọi tên không được gửi AI');
 let releaseReply,lateSpeak=0;
 c.state='listening';c.h.recognize=async()=>({text:'Câu hỏi thử',needs_repeat:false});
 c.h.reply=async(text,isCurrent)=>{await new Promise(resolve=>releaseReply=resolve);if(isCurrent())lateSpeak++;return false};
 const reply=c.handle(new Float32Array(16000),16000,false,3);
 await new Promise(resolve=>setImmediate(resolve));
 c.pending.add(reply);const stopReply=c.stop();releaseReply();await Promise.all([reply,stopReply]);
 assert.equal(lateSpeak,0,'kết quả AI đến sau lúc tắt không được tự phát');assert.equal(c.state,'off');
 console.log('Emily conversation: cancel recognition, reject non-wake, cancel late AI PASS');
})().catch(error=>{console.error(error);process.exit(1)});
(async()=>{
 let processor,playing=true,calls=0,stopped=0;
 sandbox.navigator={mediaDevices:{getUserMedia:async()=>({getTracks:()=>[{stop:()=>stopped++}]})}};
 sandbox.AudioContext=class {
  constructor(){this.sampleRate=16000;this.state='running'}
  async resume(){} async close(){this.state='closed'}
  createMediaStreamSource(){return {connect(){},disconnect(){}}}
  createScriptProcessor(){processor={connect(){},disconnect(){}};return processor}
 };
 const c=new sandbox.window.EmilyVoice.Conversation({state(){},isPlaying:()=>playing,recognize:async()=>{calls++;return {detected:false,text:'giọng đang phát'}},stopAudio:async()=>{},error:error=>{throw error}});
 try {
  await c.start();
  const frame=block=>processor.onaudioprocess({inputBuffer:{getChannelData:()=>block}});
  for(let i=0;i<6;i++)frame(speech);for(let i=0;i<7;i++)frame(silence);
  assert.equal(calls,0,'không nhận chính giọng của audio controls');
  playing=false;
  for(let i=0;i<6;i++)frame(speech);for(let i=0;i<7;i++)frame(silence);
  await new Promise(resolve=>setImmediate(resolve));assert.equal(calls,1,'mic tiếp tục sau khi audio dừng');
 } finally {await c.stop()}
 assert.equal(stopped,1,'tắt trò chuyện phải ngắt track mic');
 console.log('Emily audio: ignore playback, resume listening, stop mic PASS');
})().catch(error=>{console.error(error);process.exit(1)});
