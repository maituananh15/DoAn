const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync(require('node:path').join(__dirname,'../pc_ai_ui/app.js'),'utf8');
function harness(){
 const nodes={};
 function node(id){return nodes[id]??=( {disabled:false,hidden:true,textContent:'',value:'',classList:{add(){},remove(){}},addEventListener(){},removeEventListener(){},pause(){},load(){},removeAttribute(){}} );}
 const context=vm.createContext({document:{getElementById:node},window:{addEventListener(){}},performance,Blob,ArrayBuffer,DataView,Float32Array,Math,Number,String,URL,setInterval,clearInterval,setTimeout,clearTimeout,console,
 fetch:async()=>({ok:true,json:async()=>({tts_ready:true,rag_ready:true})}),navigator:{mediaDevices:{getUserMedia:async()=>{throw Object.assign(new Error(),{name:'NotAllowedError'});}}}});
 vm.runInContext(code,context);
 return {context,nodes,run:text=>vm.runInContext(text,context)};
}
(async()=>{
 const h=harness();
 h.run('setBusy(true)');assert.equal(h.nodes.stop.disabled,true,'Dừng đọc không được mở khi đang đợi RAG');
 const wav=await h.run('encodeWav([new Float32Array([0,.5,-.5,1,-1,0])],48000)').arrayBuffer();
 const view=new DataView(wav);assert.equal(view.getUint32(24,true),16000);assert.equal(view.getUint32(40,true),4);assert.equal(wav.byteLength,48);
 h.run('setBusy(false)');await h.nodes.record.onclick();
 assert.equal(h.nodes.ask.disabled,false);assert.match(h.nodes.error.textContent,/quyền mic/);
 assert.equal(h.nodes.error.hidden,false);
 // Không thay câu trả lời nếu giọng nói lỗi; giữ nút đọc lại.
 h.run("$('answer').textContent='Câu trả lời đã hiện'");
 h.context.fetch=async()=>({ok:false,status:502,json:async()=>({error:'TTS lỗi'})});
 await h.run('speak(["Xin chào."])');assert.equal(h.nodes.answer.textContent,'Câu trả lời đã hiện');assert.equal(h.nodes.ask.disabled,false);
 const cancel=harness();let finish;
 cancel.context.fetch=()=>new Promise(resolve=>{finish=()=>resolve({ok:true,headers:{get:()=>1},blob:async()=>new Blob(['wave'])});});
 const speaking=cancel.run('speak(["Đoạn đang tạo."])');
 const stopping=cancel.run('stopReading()');
 assert.equal(cancel.nodes.ask.disabled,true,'Dừng phát phải đợi TTS đang chạy xong trước lượt mới');
 finish();await stopping;await speaking;
 assert.equal(cancel.nodes.ask.disabled,false);
 const mic=harness();let stopped=0,closed=0,tick,clock=0,submitted;
 mic.context.performance={now:()=>clock};
 mic.context.setInterval=callback=>{tick=callback;return 1};mic.context.clearInterval=()=>{};
 mic.context.navigator.mediaDevices.getUserMedia=async()=>({getTracks:()=>[{stop:()=>stopped++}]});
 mic.context.AudioContext=class {
  constructor(){this.sampleRate=48000}
  async resume(){} async close(){closed++}
  createMediaStreamSource(){return {connect(){},disconnect(){}}}
  createScriptProcessor(){return {connect(){},disconnect(){}}}
 };
 mic.context.fetch=async(path,options)=>{
  if(path==='/api/transcribe'){submitted=options.body;return {ok:true,json:async()=>({text:'Tôi muốn hỏi bảo hiểm.',needs_repeat:false,elapsed_seconds:.4})};}
  return {ok:true,json:async()=>({tts_ready:true,rag_ready:true})};
 };
 await mic.nodes.record.onclick();
 for(let i=0;i<31;i++)mic.run('recording.processor.onaudioprocess({inputBuffer:{getChannelData:()=>new Float32Array(48000)}})');
 clock=31000;tick();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(stopped,1);assert.equal(closed,1);assert.equal(submitted.size,960044);
 assert.equal(mic.nodes.question.value,'Tôi muốn hỏi bảo hiểm.');assert.equal(mic.nodes.ask.disabled,false);
 console.log('PC UI: 6 checks PASS (state, WAV16k, mic denied, TTS failure, cancel pending synthesis, mic success/30s/cleanup).');
})().catch(error=>{console.error(error);process.exit(1)});
// Hủy ở tầng askText cũng phải đợi đoạn được tạo trước, không chỉ speak trực tiếp.
(async()=>{
 const h=harness();let releasePrefetch,startedPrefetch;
 const prefetchStarted=new Promise(resolve=>startedPrefetch=resolve);
 h.run("$('player').play=async()=>{}; $('question').value='Câu hỏi thử'");
 h.context.fetch=async(path)=>{
  if(path==='/api/chat')return {ok:true,json:async()=>({answer:'Nội dung',chunks:['Đoạn một','Đoạn hai'],elapsed_seconds:.1})};
  if(path==='/api/tts'){
   if(!h.prefetched){h.prefetched=true;return {ok:true,headers:{get:()=>1},blob:async()=>new Blob(['first'])}}
   startedPrefetch();return new Promise(resolve=>releasePrefetch=()=>resolve({ok:true,headers:{get:()=>1},blob:async()=>new Blob(['second'])}));
  }
 };
 const asking=h.run("askText('Câu hỏi thử')");await prefetchStarted;
 const stopping=h.run('stopReading()');
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(h.nodes.ask.disabled,true,'askText không được mở nút khi prefetch còn chạy');
 releasePrefetch();await Promise.all([asking,stopping]);assert.equal(h.nodes.ask.disabled,false);
 console.log('PC UI: cancel askText while prefetch pending PASS');
})().catch(error=>{console.error(error);process.exit(1)});
// Câu đệm chỉ phát khi AI trả lời chậm hơn ~1,2 giây; trả lời nhanh thì không phát.
(async()=>{
 const fakeTimers=h=>{const timers=[];h.context.setTimeout=(cb,ms)=>{timers.push({cb,ms});return timers.length};h.context.clearTimeout=id=>{if(timers[id-1])timers[id-1].cleared=true};return timers;};
 const slow=harness();const timers=fakeTimers(slow);let fillerFetched=0,played=0,releaseChat;
 slow.context.Audio=class{play(){played++;setImmediate(()=>this.onended&&this.onended());return Promise.resolve();}};
 slow.context.fetch=async path=>{
  if(path==='/api/chat')return new Promise(resolve=>releaseChat=()=>resolve({ok:true,json:async()=>({answer:'Trả lời chậm',chunks:[],elapsed_seconds:2})}));
  if(path==='/api/filler'){fillerFetched++;return {ok:true,status:200,blob:async()=>new Blob(['filler'])};}
  return {ok:true,json:async()=>({})};
 };
 const asking=slow.run("askText('Câu hỏi chậm')");
 await new Promise(resolve=>setImmediate(resolve));
 const timer=timers.find(t=>t.ms===1200);assert.ok(timer,'phải hẹn giờ câu đệm 1,2 giây');
 timer.cb();for(let i=0;i<4;i++)await new Promise(resolve=>setImmediate(resolve));
 assert.equal(fillerFetched,1);assert.equal(played,1);
 releaseChat();await asking;assert.equal(slow.nodes.answer.textContent,'Trả lời chậm');
 const fast=harness();const fastTimers=fakeTimers(fast);let fastFiller=0;
 fast.context.fetch=async path=>{if(path==='/api/filler')fastFiller++;return {ok:true,json:async()=>({answer:'Trả lời nhanh',chunks:[],elapsed_seconds:.2})};};
 await fast.run("askText('Câu hỏi nhanh')");
 assert.equal(fastTimers.find(t=>t.ms===1200).cleared,true);assert.equal(fastFiller,0);
 console.log('PC UI: filler only when slow PASS');
})().catch(error=>{console.error(error);process.exit(1)});
