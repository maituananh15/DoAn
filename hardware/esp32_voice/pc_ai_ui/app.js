'use strict';
const $ = id => document.getElementById(id);
const player = $('player');
let busy = false, recording = null, chunks = [], turn = 0, activeURL = null, pendingPlayback = null, voiceSession = false;
let conversation;
let stoppingAudio = 0;
const face = state => window.EmilyFace?.set(state);
const pendingTTS = new Set();
const seconds = n => `${Number(n).toFixed(2)} giây`;
function status(text) { $('status').textContent = text; }
function showError(error) { $('error').textContent = error.message || String(error); $('error').hidden = false; }
function clearError() { $('error').hidden = true; }
function setBusy(value) {
  busy = value;
  for (const id of ['ask','preview','replay']) $(id).disabled = value || voiceSession || (id === 'replay' && !chunks.length);
  $('record').disabled = voiceSession || (value && !recording);
  $('question').disabled = voiceSession;
  $('voiceToggle').disabled = !voiceSession && value;
  $('stop').disabled = true;
}
async function api(path, data, signal) {
  const response = await fetch(path, {method:'POST',headers:{'Content-Type':data instanceof Blob ? 'audio/wav' : 'application/json'},body:data instanceof Blob ? data : JSON.stringify(data),signal});
  if (!response.ok) {
    let detail;
    try { detail = (await response.json()).error; } catch {}
    throw new Error(detail || `Xử lý chưa hoàn tất (${response.status}).`);
  }
  return response;
}
async function health() {
  try {
    const response = await fetch('/api/health');
    if (!response.ok) throw new Error('Không kiểm tra được dịch vụ.');
    const result = await response.json();
    const ready = result.tts_ready && result.rag_ready;
    $('health').textContent = ready ? `AI và giọng nữ đã sẵn sàng${result.asr_device === 'cpu' ? ' · Đang chạy CPU' : ''}` : `Chưa sẵn sàng: ${[!result.rag_ready && 'AI trả lời', !result.tts_ready && 'giọng nữ'].filter(Boolean).join(', ')}`;
    $('health').className = ready ? 'ready' : '';
  } catch { $('health').textContent = 'Mất kết nối với trang thử. Hãy kiểm tra lại.'; }
}
async function stopReading() {
  stoppingAudio++;
  const stoppedTurn = ++turn;
  if (pendingPlayback) pendingPlayback();
  player.pause();
  if (activeURL) { URL.revokeObjectURL(activeURL); activeURL = null; }
  player.removeAttribute('src'); player.load();
  face('idle');
  setBusy(true);
  status('Đã dừng phát. Đang chờ đoạn giọng đang tạo kết thúc…');
  await Promise.allSettled([...pendingTTS]);
  stoppingAudio--;
  if (!stoppingAudio && stoppedTurn === turn) { setBusy(false); status('Đã dừng đọc. Có thể gửi câu hỏi tiếp theo.'); }
}
function playBlob(blob, id) {
  if (id !== turn) return Promise.resolve();
  if (activeURL) URL.revokeObjectURL(activeURL);
  activeURL = URL.createObjectURL(blob); player.src = activeURL;
  return new Promise((resolve, reject) => {
    let settled = false;
    const cleanup = () => { player.removeEventListener('ended', done); player.removeEventListener('error', fail); pendingPlayback = null; };
    const done = () => { if (settled) return; settled = true; cleanup(); resolve(); };
    const fail = () => { if (settled) return; settled = true; cleanup(); reject(new Error('Không phát được âm thanh. Hãy kiểm tra loa rồi bấm Đọc lại.')); };
    pendingPlayback = done;
    player.addEventListener('ended', done); player.addEventListener('error', fail);
    player.play().catch(error => {
      if (error.name === 'NotAllowedError') status('Trình duyệt chặn tự phát. Bấm nút phát trên thanh âm thanh để nghe.');
      else fail();
    });
  });
}
async function speak(parts, started = performance.now()) {
  if (!parts.length) return false;
  window.EmilyFace?.attach(player);
  const id = ++turn;
  setBusy(true);
  $('stop').disabled = false;
  let first = true;
  // Mỗi kết quả được bọc ngay để lỗi prefetch không thành unhandled rejection.
  const generate = text => {
    const request = api('/api/tts',{text}).then(async response => ({blob:await response.blob(),elapsed:response.headers.get('X-Elapsed-Seconds')})).then(value=>({value}),error=>({error}));
    pendingTTS.add(request);
    request.then(() => pendingTTS.delete(request));
    return request;
  };
  let next = generate(parts[0]);
  try {
    for (let i = 0; i < parts.length && id === turn; i++) {
      status(`Đang tạo giọng nữ, đoạn ${i+1}/${parts.length}…`);
      face('thinking');
      const result = await next;
      if (id !== turn) break;
      if (result.error) throw result.error;
      if (first) {
        $('ttsTime').textContent = seconds(result.value.elapsed);
        $('firstTime').textContent = seconds((performance.now()-started)/1000);
        first = false;
      }
      if (i+1 < parts.length) next = generate(parts[i+1]);
      status(`Đang đọc bằng giọng nữ, đoạn ${i+1}/${parts.length}.`);
      face('speaking');
      await playBlob(result.value.blob, id);
    }
    if (id === turn) status('Đã đọc xong. Bạn có thể thu hoặc nhập câu hỏi tiếp theo.');
    return id === turn;
  } catch (error) { if (id === turn) { showError(error); status('Đọc chưa hoàn tất. Nội dung câu trả lời vẫn được giữ.'); } return false; }
  finally { if (id === turn) { await Promise.allSettled([...pendingTTS]); if (!stoppingAudio) setBusy(false); face('idle'); } }
}
const FILLER_DELAY_MS = 1200;
let fillerPlayback = Promise.resolve();
// Câu đệm thu sẵn, chỉ phát khi AI chưa trả lời sau FILLER_DELAY_MS; lỗi câu đệm không ảnh hưởng câu trả lời.
async function playFiller(isCurrent) {
  try {
    const response = await fetch('/api/filler');
    if (!response.ok || response.status === 204 || !isCurrent()) return;
    const url = URL.createObjectURL(await response.blob());
    const audio = new Audio(url);
    fillerPlayback = new Promise(resolve => { audio.onended = audio.onerror = () => { URL.revokeObjectURL(url); resolve(); }; });
    await audio.play();
  } catch { fillerPlayback = Promise.resolve(); }
}
async function askText(text, isCurrent = () => true) {
  window.EmilyFace?.attach(player);
  clearError(); setBusy(true);
  chunks = []; $('answer').textContent = 'Đang tìm thông tin và tạo câu trả lời…';
  for (const id of ['ragTime','ttsTime','firstTime']) $(id).textContent = '—';
  const started = performance.now();
  status('AI đang tìm thông tin và trả lời…');
  face('thinking');
  let fillerStarted = Promise.resolve();
  const fillerTimer = setTimeout(() => { fillerStarted = playFiller(isCurrent); }, FILLER_DELAY_MS);
  try {
    const result = await (await api('/api/chat',{text})).json();
    clearTimeout(fillerTimer);
    if (!isCurrent()) return false;
    $('answer').textContent = result.answer; chunks = result.chunks;
    $('ragTime').textContent = seconds(result.elapsed_seconds);
    await fillerStarted;
    await Promise.race([fillerPlayback, new Promise(resolve => setTimeout(resolve, 4000))]);
    return await speak(chunks, started);
  } catch (error) { clearTimeout(fillerTimer); if (isCurrent()) { $('answer').textContent = 'Chưa có câu trả lời hoàn tất cho lượt này.'; showError(error); status('Chưa lấy được câu trả lời. Bạn có thể gửi lại.'); } return false; }
  finally { if (!stoppingAudio) setBusy(false); if (!voiceSession) face('idle'); }
}
$('ask').onclick = async () => {
  if (busy || voiceSession) return;
  const text = $('question').value.trim();
  if (!text) return showError(new Error('Hãy thu hoặc nhập câu hỏi trước.'));
  await askText(text);
};
$('preview').onclick = async () => { clearError(); await speak(['Xin chào! Mình là Emily, trợ lý tư vấn bảo hiểm xã hội. Bạn muốn hỏi điều gì?']); };
$('replay').onclick = async () => { if (chunks.length) { clearError(); await speak(chunks); } };
$('stop').onclick = stopReading;
$('refresh').onclick = health;
function encodeWav(blocks, sourceRate) {
  const total = blocks.reduce((n,b)=>n+b.length,0), input = new Float32Array(total);
  let offset = 0;
  for (const block of blocks) { input.set(block,offset); offset += block.length; }
  const ratio = sourceRate/16000, count = Math.floor(total/ratio);
  const data = new ArrayBuffer(44+count*2), view = new DataView(data);
  const ascii = (position,text) => [...text].forEach((c,i)=>view.setUint8(position+i,c.charCodeAt(0)));
  ascii(0,'RIFF');view.setUint32(4,36+count*2,true);ascii(8,'WAVE');ascii(12,'fmt ');view.setUint32(16,16,true);
  view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,16000,true);view.setUint32(28,32000,true);
  view.setUint16(32,2,true);view.setUint16(34,16,true);ascii(36,'data');view.setUint32(40,count*2,true);
  for (let i=0;i<count;i++) {
    const from=Math.floor(i*ratio),to=Math.min(total,Math.max(from+1,Math.floor((i+1)*ratio)));
    let sample=0;for(let j=from;j<to;j++)sample+=input[j];sample=Math.max(-1,Math.min(1,sample/(to-from)));
    view.setInt16(44+i*2,Math.round(sample*(sample<0?32768:32767)),true);
  }
  return new Blob([data],{type:'audio/wav'});
}
async function finishRecording() {
  const capture = recording;
  if (!capture) return;
  recording = null;
  clearInterval(capture.timer);
  capture.processor.disconnect();capture.source.disconnect();capture.stream.getTracks().forEach(t=>t.stop());
  await capture.context.close();
  $('record').textContent = 'Thu bằng mic';$('record').classList.remove('recording');$('recordTime').textContent = '';
  status('Đang nhận dạng lời nói…');setBusy(true);
  face('thinking');
  try {
    const result = await (await api('/api/transcribe',encodeWav(capture.blocks,capture.rate))).json();
    $('question').value = result.text;
    $('asrTime').textContent = seconds(result.elapsed_seconds);
    status(result.needs_repeat ? 'Chưa nghe rõ. Hãy thu lại hoặc nhập câu hỏi; chưa gửi sang AI.' : 'Đã nhận dạng. Kiểm tra câu hỏi rồi bấm Gửi câu hỏi.');
  } catch(error) { showError(error);status('Chưa nhận dạng được. Hãy thử lại.'); }
  finally { setBusy(false); face('idle'); }
}
$('record').onclick = async () => {
  if (recording) return finishRecording();
  if (busy) return;
  clearError();setBusy(true);
  player.pause();
  let stream, context;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Trình duyệt chưa hỗ trợ mic ở trang này. Hãy mở bằng Chrome tại địa chỉ localhost.');
    stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true},video:false});
    context = new AudioContext();await context.resume();
    const source=context.createMediaStreamSource(stream),processor=context.createScriptProcessor(4096,1,1);
    const capture={stream,context,source,processor,blocks:[],rate:context.sampleRate,started:performance.now(),samples:0};
    recording=capture;
    processor.onaudioprocess=event=>{
      if(recording!==capture)return;
      const input=event.inputBuffer.getChannelData(0),remaining=Math.max(0,Math.floor(capture.rate*30)-capture.samples);
      const block=new Float32Array(input.subarray(0,remaining));capture.blocks.push(block);capture.samples+=block.length;
    };
    source.connect(processor);processor.connect(context.destination);
    capture.timer=setInterval(()=>{
      const elapsed=(performance.now()-capture.started)/1000;
      $('recordTime').textContent=`${Math.min(30,elapsed).toFixed(0)} / 30 giây`;
      if(elapsed>=30)finishRecording();
    },200);
    $('record').disabled=false;$('record').textContent='Kết thúc thu';$('record').classList.add('recording');
    $('stop').disabled=true;status('Đang thu mic. Nói câu hỏi rồi bấm Kết thúc thu.');
    face('listening');
  } catch(error) {
    stream?.getTracks().forEach(t=>t.stop());if(context)await context.close();
    showError(new Error(error.name==='NotAllowedError'?'Chưa được cấp quyền mic. Hãy cho phép mic trong trình duyệt rồi thử lại.':error.message));
    setBusy(false);
  }
};
if (window.EmilyVoice) {
  conversation = new window.EmilyVoice.Conversation({
    state(state, message) {
      voiceSession = state !== 'off';
      $('voiceToggle').textContent = voiceSession ? 'Tắt trò chuyện' : 'Bật trò chuyện';
      $('voiceToggle').setAttribute('aria-pressed', String(voiceSession));
      $('micNote').textContent = voiceSession ? 'Mic đang bật · Emily chỉ nhận lời khi đang chờ gọi hoặc nghe câu hỏi.' : 'Mic đang tắt · Bấm Bật trò chuyện để bắt đầu.';
      status(message); face(state); setBusy(busy);
      $('voiceToggle').disabled = ['starting','stopping'].includes(state) || (!voiceSession && busy);
      if (state === 'off') setBusy(false);
    },
    recognize: async (pcm, rate, waking) => (await api(waking ? '/api/wake' : '/api/transcribe',encodeWav([pcm],rate))).json(),
    transcript(result) { $('question').value = result.text; $('asrTime').textContent = seconds(result.elapsed_seconds); },
    say: text => speak([text]),
    reply: askText,
    stopAudio: stopReading,
    isPlaying: () => !player.paused && !player.ended,
    error: showError
  });
  $('voiceToggle').onclick = async () => {
    if (voiceSession) await conversation.stop();
    else { clearError(); window.EmilyFace?.attach(player); await conversation.start(); }
  };
}
window.addEventListener('pagehide',()=>{conversation?.stop();if(recording){clearInterval(recording.timer);recording.stream.getTracks().forEach(t=>t.stop());recording.context.close();}player.pause();});
health();
