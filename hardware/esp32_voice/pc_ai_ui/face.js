'use strict';
(() => {
  const canvas = document.getElementById('face');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  let state = 'idle', analyser, samples, audioContext, source, player, nextBlink = 2000;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  function pill(x,y,w,h,r) { ctx.beginPath(); ctx.roundRect(x,y,w,h,r); ctx.fill(); }
  function frame(time) {
    ctx.fillStyle = '#101820'; ctx.fillRect(0,0,640,360);
    const waiting = ['processing','thinking','starting'].includes(state);
    const listening = state === 'listening';
    let openness = 0;
    if (analyser && player && !player.paused) {
      analyser.getByteTimeDomainData(samples);
      let sum = 0; for (const v of samples) sum += ((v-128)/128) ** 2;
      openness = Math.min(1, Math.sqrt(sum/samples.length)*6);
    }
    if (time > nextBlink + 150) nextBlink = time + 2500 + Math.random()*3500;
    const blink = !reduced && time >= nextBlink && time <= nextBlink+150;
    const drift = !reduced && waiting ? Math.sin(time/500)*12 : 0;
    const eyeH = blink ? 7 : listening ? 94 : 78;
    ctx.fillStyle = state === 'error' ? '#efab8a' : '#88d6ec';
    ctx.shadowColor = ctx.fillStyle; ctx.shadowBlur = 16;
    pill(166+drift, 145-eyeH/2, 90, eyeH, 30);
    pill(384+drift, 145-eyeH/2, 90, eyeH, 30);
    ctx.shadowBlur = 5;
    if (openness > .04) pill(280,236-openness*12,80,8+openness*43,22);
    else { ctx.strokeStyle = ctx.fillStyle; ctx.lineWidth = 7; ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(283,239); ctx.quadraticCurveTo(320,263,357,239); ctx.stroke(); }
    ctx.shadowBlur = 0;
    if (listening || state === 'wake') {
      ctx.fillStyle = listening ? '#b9e9b2' : '#88d6ec';
      ctx.beginPath(); ctx.arc(320,312,4,0,Math.PI*2); ctx.fill();
    }
    requestAnimationFrame(frame);
  }
  window.EmilyFace = {
    set(value) { state = value; },
    async attach(element) {
      try {
        if (!audioContext) {
          audioContext = new AudioContext(); player = element;
          source = audioContext.createMediaElementSource(element);
          analyser = audioContext.createAnalyser(); analyser.fftSize = 512;
          samples = new Uint8Array(analyser.fftSize);
          source.connect(analyser); analyser.connect(audioContext.destination);
        }
        if (audioContext.state === 'suspended') await audioContext.resume();
      } catch (error) { console.warn('Không đọc được mức âm thanh cho miệng Emily:', error); }
    }
  };
  requestAnimationFrame(frame);
})();
