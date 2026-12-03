'use strict';
(() => {
  class UtteranceDetector {
    constructor(rate, maxSeconds = 30) { this.rate = rate; this.limit = Math.floor(rate * maxSeconds); this.reset(); }
    reset() { this.active = false; this.blocks = []; this.count = 0; this.voiced = 0; this.quiet = 0; this.pre = []; this.preCount = 0; }
    push(input) {
      const block = new Float32Array(input);
      let power = 0;
      for (const sample of block) power += sample * sample;
      const voice = Math.sqrt(power / block.length) >= .012;
      if (!this.active) {
        if (!voice) {
          this.pre.push(block); this.preCount += block.length;
          while (this.preCount > this.rate * .25 && this.pre.length > 1) this.preCount -= this.pre.shift().length;
          return null;
        }
        this.active = true; this.blocks = this.pre; this.count = this.preCount; this.pre = []; this.preCount = 0;
      }
      const clipped = block.subarray(0, Math.max(0, this.limit - this.count));
      this.blocks.push(clipped); this.count += clipped.length;
      if (voice) { this.voiced += clipped.length; this.quiet = 0; } else this.quiet += clipped.length;
      if (this.quiet < this.rate * .7 && this.count < this.limit) return null;
      let result = null;
      if (this.voiced >= this.rate * .25) {
        result = new Float32Array(this.count); let offset = 0;
        for (const part of this.blocks) { result.set(part, offset); offset += part.length; }
      }
      this.reset(); return result;
    }
  }

  class Conversation {
    constructor(hooks) { this.h = hooks; this.id = 0; this.state = 'off'; this.pending = new Set(); }
    setState(state, message) {
      this.state = state;
      if (this.context) this.detector = new UtteranceDetector(this.context.sampleRate, state === 'wake' ? 5 : 30);
      this.h.state(state, message);
    }
    current(id) { return this.id === id && this.state !== 'off' && this.state !== 'stopping'; }
    track(promise) { this.pending.add(promise); promise.finally(() => this.pending.delete(promise)); }
    async start() {
      if (this.state !== 'off') return;
      const id = ++this.id;
      this.setState('starting', 'Đang mở mic…');
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error('Trình duyệt chưa hỗ trợ mic. Hãy mở trang bằng Chrome hoặc Edge.');
        const stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true},video:false});
        if (!this.current(id)) { stream.getTracks().forEach(t => t.stop()); return; }
        this.stream = stream;
        const context = new AudioContext(); this.context = context; await context.resume();
        if (!this.current(id)) { await this.release(); return; }
        this.source = context.createMediaStreamSource(stream); this.processor = context.createScriptProcessor(4096,1,1);
        this.processor.onaudioprocess = event => {
          if (!this.current(id) || !['wake','listening'].includes(this.state)) return;
          // Thanh audio cũng có thể phát lại một đoạn cũ bằng thao tác người dùng.
          if (this.h.isPlaying?.()) { this.detector.reset(); return; }
          const waking = this.state === 'wake';
          const pcm = this.detector.push(event.inputBuffer.getChannelData(0));
          if (pcm) this.track(this.handle(pcm, context.sampleRate, waking, id));
        };
        this.source.connect(this.processor); this.processor.connect(context.destination);
        this.wake();
        this.timer = setInterval(() => {
          if (this.state === 'listening' && performance.now() > this.deadline && !this.detector.active && !this.h.isPlaying?.()) this.wake();
        },200);
      } catch (error) {
        await this.release();
        if (this.current(id)) {
          this.setState('off', 'Chưa mở được mic. Bạn có thể nhập câu hỏi.');
          this.h.error(new Error(error.name === 'NotAllowedError' ? 'Hãy cho phép mic trong trình duyệt rồi bấm Bật trò chuyện.' : error.message));
        }
      }
    }
    wake(message = 'Mic đang bật · Gọi “Hi Emily” hoặc “hai e mi ly”.') { this.setState('wake', message); }
    listen(seconds) { this.deadline = performance.now() + seconds * 1000; this.setState('listening', 'Emily đang nghe câu hỏi… Nói xong, ngừng khoảng một giây.'); }
    async settleListening(id, seconds) {
      await new Promise(resolve => setTimeout(resolve,350));
      if (this.current(id)) this.listen(seconds);
    }
    async handle(pcm, rate, waking, id) {
      this.setState('processing', waking ? 'Đang nhận câu gọi…' : 'Đang nhận dạng câu hỏi…');
      try {
        const result = await this.h.recognize(pcm, rate, waking);
        if (!this.current(id)) return;
        if (waking) {
          if (!result.detected) { this.wake(`Chờ “Hi Emily” · Vừa nghe: ${result.text || '(chưa rõ)'}`); return; }
          this.setState('speaking', 'Emily đang chào bạn…');
          const played = await this.h.say('Xin chào! Mình là Emily, trợ lý tư vấn bảo hiểm xã hội. Bạn muốn hỏi điều gì? Mình đang nghe.');
          if (played === false) { if (this.current(id)) this.wake('Chưa phát được lời chào. Kiểm tra loa rồi gọi lại Emily.'); return; }
          await this.settleListening(id,20);
        } else {
          this.h.transcript(result);
          if (result.needs_repeat || !result.text.trim()) {
            this.setState('speaking', 'Chưa nghe rõ, Emily sẽ hỏi lại…');
            await this.h.say('Mình chưa nghe rõ. Bạn nói lại câu hỏi nhé.');
            await this.settleListening(id,20); return;
          }
          this.setState('processing', 'Emily đang tìm thông tin và trả lời…');
          const ok = await this.h.reply(result.text, () => this.current(id));
          if (!this.current(id)) return;
          if (ok === false) this.wake('Lượt trả lời chưa hoàn tất. Có thể gọi Emily để thử lại.');
          else await this.settleListening(id,10);
        }
      } catch (error) {
        if (this.current(id)) { this.h.error(error); this.wake('Chưa xử lý được. Gọi Emily để thử lại.'); }
      }
    }
    async release() {
      clearInterval(this.timer);
      this.stream?.getTracks().forEach(t => t.stop()); this.stream = null;
      this.processor?.disconnect(); this.source?.disconnect(); this.processor = this.source = null;
      const context = this.context; this.context = null;
      if (context && context.state !== 'closed') await context.close();
    }
    async stop() {
      if (this.state === 'off' || this.state === 'stopping') return;
      ++this.id; this.setState('stopping', 'Đã tắt mic. Đang kết thúc lượt xử lý…');
      await this.release();
      await this.h.stopAudio();
      await Promise.allSettled([...this.pending]);
      this.setState('off', 'Mic đã tắt. Bạn có thể nhập câu hỏi hoặc bật trò chuyện lại.');
    }
  }
  window.EmilyVoice = {UtteranceDetector, Conversation};
})();
