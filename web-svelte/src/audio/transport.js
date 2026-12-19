/* Audio lifetime is independent of component renders. PCM chunks never enter reactive state. */
export function createAudio(onChange,onError){
  let audioContext=null,micStream=null,source=null,worklet=null,mutedGain=null,recording=null,playSource=null,workletLoaded=false;
  async function prepare(){
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia)throw Error("Микрофон недоступен: нужен доверенный HTTPS. Открой сайт напрямую в Chrome или Safari.");
    const Context=window.AudioContext||window.webkitAudioContext;
    if(!Context)throw Error("Браузер не поддерживает голосовой режим.");
    audioContext=audioContext||new Context();
    if(!audioContext.audioWorklet)throw Error("Браузер не поддерживает AudioWorklet.");
    const resume=audioContext.resume().then(()=>null,e=>e);
    try{micStream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}})}
    catch(e){throw Error("Не удалось включить микрофон. Проверь разрешения браузера и доступность устройства. ("+e.name+")")}
    micStream.getTracks().forEach(t=>t.enabled=false);
    const failure=await resume;if(failure)throw failure;
    if(!workletLoaded){await audioContext.audioWorklet.addModule(import.meta.env.BASE_URL+"pcm-worklet.js");workletLoaded=true}
  }
  function stopCapture(){
    if(source){source.disconnect();source=null}if(worklet){worklet.port.onmessage=null;worklet.disconnect();worklet=null}if(mutedGain){mutedGain.disconnect();mutedGain=null}
    if(micStream)micStream.getTracks().forEach(t=>t.enabled=false);
    const r=recording;recording=null;if(r)onChange(false,false);return r
  }
  function stopPlayback(){if(playSource){try{playSource.onended=null;playSource.stop()}catch{}playSource=null}}
  function release(){stopCapture();stopPlayback();if(micStream){micStream.getTracks().forEach(t=>t.stop());micStream=null}}
  function start(r,generation,manual,onLimit,languageMode="auto"){
    if(recording||!micStream)return false;
    stopPlayback();
    try{
      micStream.getTracks().forEach(t=>t.enabled=true);
      source=audioContext.createMediaStreamSource(micStream);worklet=new AudioWorkletNode(audioContext,"pcm-capture");mutedGain=audioContext.createGain();mutedGain.gain.value=0;
      source.connect(worklet);worklet.connect(mutedGain);mutedGain.connect(audioContext.destination);
      const rec={id:r.id,generation,languageMode,parts:[],frames:0,speech:false,lastVoice:0,rate:audioContext.sampleRate,max:r.max_seconds};recording=rec;
      worklet.port.onmessage=e=>{
        if(recording!==rec)return;
        if(e.data==="flushed"){rec.flushDone?.();return}
        const data=e.data;rec.parts.push(data);rec.frames+=data.length;let sq=0;for(let i=0;i<data.length;i++)sq+=data[i]*data[i];
        const ms=rec.frames/rec.rate*1000;
        if(Math.sqrt(sq/data.length)>.016){rec.speech=true;rec.lastVoice=ms}
        if(!rec.sending&&(ms>=rec.max*1000-150||(!manual&&r.auto_send&&rec.speech&&ms-rec.lastVoice>=r.silence_ms)))onLimit()
      };onChange(true,false);return true
    }catch(e){stopCapture();onError("Не удалось начать запись: "+e.message);return false}
  }
  async function take(){
    const pending=recording;if(!pending||pending.sending)return null;
    pending.sending=true;onChange(true,true);
    if(worklet){await new Promise(resolve=>{let timer=setTimeout(resolve,150);pending.flushDone=()=>{clearTimeout(timer);resolve()};worklet.port.postMessage("flush")})}
    if(recording!==pending)return null;
    return stopCapture()
  }
  async function play(wav,isCurrent,onEnded){
    stopPlayback();const buffer=await audioContext.decodeAudioData(wav);if(!isCurrent())return;
    await audioContext.resume();if(!isCurrent())return;
    const s=audioContext.createBufferSource();s.buffer=buffer;s.connect(audioContext.destination);playSource=s;
    s.onended=()=>{if(playSource!==s)return;playSource=null;if(isCurrent())onEnded()};s.start()
  }
  return {prepare,start,take,stopCapture,stopPlayback,release,play,recording:()=>!!recording}
}
export function pcm16(rec){
  const all=new Float32Array(rec.frames);let offset=0;for(const p of rec.parts){all.set(p,offset);offset+=p.length}
  const n=Math.min(rec.max*16000,Math.floor(all.length*16000/rec.rate)),out=new ArrayBuffer(n*2),view=new DataView(out),ratio=rec.rate/16000;
  for(let i=0;i<n;i++){let start=Math.floor(i*ratio),end=Math.max(start+1,Math.floor((i+1)*ratio)),sum=0;for(let j=start;j<end&&j<all.length;j++)sum+=all[j];let x=Math.max(-1,Math.min(1,sum/(end-start)));view.setInt16(i*2,Math.round(x*32767),true)}return out
}
