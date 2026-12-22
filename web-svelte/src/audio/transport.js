/* Audio lifetime is independent of component renders. PCM chunks never enter reactive state.
 * Keep the graph ready for the lesson, but gate samples in the worklet AND disable the track
 * between explicit recordings. No pre-roll, no model/VAD changes. */
const TRACK_SETTINGS=["autoGainControl","echoCancellation","noiseSuppression","sampleRate","channelCount"];
const readyTimeoutMs=5000,flushTimeoutMs=750;
export function createAudio(onChange,onError,options={}){
  let audioContext=null,micStream=null,source=null,worklet=null,mutedGain=null,recording=null,playSource=null,workletLoaded=false;
  let ready=false,serial=0,lifetime=0,readyWait=null;
  function enableTracks(enabled){
    micStream?.getTracks().forEach(t=>{t.enabled=enabled})
  }
  function captureSettings(){
    const settings=micStream?.getAudioTracks()[0]?.getSettings?.()||{};
    return Object.fromEntries(TRACK_SETTINGS.map(k=>[k,typeof settings[k]==="boolean"||typeof settings[k]==="number"?settings[k]:null]))
  }
  function notifyReady(ok){
    const cb=readyWait;readyWait=null;cb?.(ok)
  }
  function destroyGraph(){
    ready=false;notifyReady(false);
    if(source){source.disconnect();source=null}
    if(worklet){worklet.port.onmessage=null;worklet.onprocessorerror=null;worklet.disconnect();worklet=null}
    if(mutedGain){mutedGain.disconnect();mutedGain=null}
  }
  function failRecording(message){
    stopCapture();onError(message)
  }
  function handleMessage(e,node){
    if(node!==worklet)return;
    const msg=e.data;
    if(msg?.type==="ready"){ready=true;notifyReady(true);return}
    const rec=recording;
    if(!rec||msg?.id!==rec.captureId)return;
    if(msg.type==="flushed"){
      const valid=rec.sending&&msg.frames===rec.frames&&msg.chunks===rec.nextSeq;
      rec.flushDone?.(valid);return
    }
    if(msg.type==="limit"){
      if(!rec.sending)rec.onLimit();return
    }
    if(msg.type!=="chunk")return;
    const data=msg.data;
    if(!(data instanceof Float32Array)||msg.seq!==rec.nextSeq||!data.length||
       rec.frames+data.length>rec.maxFrames){
      failRecording("Запись получена не полностью. Попробуй ещё раз.");return
    }
    rec.nextSeq++;
    rec.parts.push(data);rec.frames+=data.length;
    const now=performance.now();
    if(rec.firstChunkMs===null)rec.firstChunkMs=Math.round(now-rec.started);
    let sq=0;for(let i=0;i<data.length;i++)sq+=data[i]*data[i];
    const rms=Math.sqrt(sq/data.length),ms=rec.frames/rec.rate*1000;
    if(rec.firstNonzeroMs===null&&rms>.0001)rec.firstNonzeroMs=Math.round(now-rec.started);
    // Existing RMS auto-send policy only. Never drop quiet manual speech.
    if(rms>.016){rec.speech=true;rec.lastVoice=ms}
    if(!rec.sending&&(ms>=rec.max*1000-150||(!rec.manual&&rec.autoSend&&rec.speech&&ms-rec.lastVoice>=rec.silenceMs)))rec.onLimit()
  }
  async function prepare(capture=true){
    if(capture&&(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia))throw Error("Микрофон недоступен: нужен доверенный HTTPS. Открой сайт напрямую в Chrome или Safari.");
    const Context=window.AudioContext||window.webkitAudioContext;
    if(!Context)throw Error("Браузер не поддерживает голосовой режим.");
    release();
    const version=lifetime;
    audioContext=audioContext||new Context();
    if(!capture){await audioContext.resume();return}
    if(!audioContext.audioWorklet)throw Error("Браузер не поддерживает AudioWorklet.");
    const resume=audioContext.resume().then(()=>null,e=>e);
    let stream;
    try{stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}})}
    catch(e){throw Error("Не удалось включить микрофон. Проверь разрешения браузера и доступность устройства. ("+e.name+")")}
    stream.getTracks().forEach(t=>t.enabled=false);
    if(version!==lifetime){stream.getTracks().forEach(t=>t.stop());throw Error("Подготовка микрофона отменена.")}
    micStream=stream;
    try{
      const failure=await resume;if(failure)throw failure;
      if(version!==lifetime)throw Error("Подготовка микрофона отменена.");
      if(!workletLoaded){
        // Standalone probe imports this module directly, while Vite supplies BASE_URL.
        await audioContext.audioWorklet.addModule(options.workletUrl??(import.meta.env?.BASE_URL??"/ui/")+"pcm-worklet.js");
        workletLoaded=true
      }
      if(version!==lifetime)throw Error("Подготовка микрофона отменена.");
      source=audioContext.createMediaStreamSource(stream);
      worklet=new AudioWorkletNode(audioContext,"pcm-capture",{processorOptions:{managedCapture:true}});
      const node=worklet;
      mutedGain=audioContext.createGain();mutedGain.gain.value=0;
      node.port.onmessage=e=>handleMessage(e,node);
      node.onprocessorerror=()=>{
        if(node!==worklet)return;
        ready=false;notifyReady(false);failRecording("Сбой микрофона. Заверши и снова открой занятие.")
      };
      // Confirm a render callback actually ran, not merely that the node exists.
      const rendered=new Promise(resolve=>{
        const timer=setTimeout(()=>{readyWait=null;resolve(false)},readyTimeoutMs);
        readyWait=ok=>{clearTimeout(timer);resolve(ok)}
      });
      source.connect(node);node.connect(mutedGain);mutedGain.connect(audioContext.destination);
      if(!await rendered||version!==lifetime)throw Error("Голосовой тракт не готов. Переподключи микрофон.")
    }catch(e){if(version===lifetime)release();throw e}
  }
  function stopCapture(){
    enableTracks(false);
    const rec=recording;recording=null;
    if(rec){
      try{worklet?.port.postMessage({type:"abort",id:rec.captureId})}catch{}
      rec.flushDone?.(false);
      onChange(false,false)
    }
    return rec
  }
  function stopPlayback(){if(playSource){try{playSource.onended=null;playSource.stop()}catch{}playSource=null}}
  function release(){
    lifetime++;stopCapture();stopPlayback();destroyGraph();
    if(micStream){micStream.getTracks().forEach(t=>t.stop());micStream=null}
  }
  function start(r,generation,manual,onLimit){
    if(recording)return false;
    if(!ready||!worklet||!micStream||!micStream.getAudioTracks().some(t=>t.readyState==="live")){
      onError("Микрофон не готов. Заверши и снова открой занятие.");return false
    }
    if(audioContext.state!=="running"){
      void audioContext.resume().catch(()=>{});
      onError("Микрофон просыпается. Нажми ещё раз.");return false
    }
    stopPlayback();
    try{
      const started=performance.now(),captureId=++serial,rate=audioContext.sampleRate;
      const rec={id:r.id,generation,captureId,parts:[],frames:0,nextSeq:0,speech:false,lastVoice:0,rate,max:r.max_seconds,
        maxFrames:Math.floor(r.max_seconds*rate),manual,autoSend:r.auto_send,silenceMs:r.silence_ms,onLimit,
        started,firstChunkMs:null,firstNonzeroMs:null,graphMs:0,track:captureSettings(),
        flushOk:false,sending:false};
      if(!Number.isSafeInteger(rec.maxFrames)||rec.maxFrames<=0)throw Error("Некорректная длительность записи");
      recording=rec;
      // This node was created during prepare(). No input is stored until arm.
      worklet.port.postMessage({type:"arm",id:captureId,maxFrames:rec.maxFrames});
      enableTracks(true);
      rec.graphMs=Math.round(performance.now()-started);
      onChange(true,false);return true
    }catch(e){stopCapture();onError("Не удалось начать запись: "+e.message);return false}
  }
  async function take(){
    const pending=recording;if(!pending||pending.sending)return null;
    pending.sending=true;onChange(true,true);
    // Do not extend recording while awaiting the final worklet acknowledgement.
    enableTracks(false);
    const ok=await new Promise(resolve=>{
      const done=value=>{clearTimeout(timer);pending.flushDone=null;resolve(value)};
      const timer=setTimeout(()=>done(false),flushTimeoutMs);
      pending.flushDone=done;
      try{worklet.port.postMessage({type:"flush",id:pending.captureId})}catch{done(false)}
    });
    if(recording!==pending)return null;
    pending.flushOk=ok;
    stopCapture();
    if(!ok){onError("Не удалось получить запись целиком. Попробуй ещё раз.");return null}
    return pending
  }
  async function play(wav,isCurrent,onEnded){
    stopPlayback();const buffer=await audioContext.decodeAudioData(wav);if(!isCurrent())return false;
    await audioContext.resume();if(!isCurrent())return false;
    if(!Number.isFinite(buffer.duration)||buffer.duration<=0)throw Error("Пустое аудио.");
    const s=audioContext.createBufferSource();s.buffer=buffer;s.connect(audioContext.destination);playSource=s;
    s.onended=()=>{if(playSource!==s)return;playSource=null;if(isCurrent())onEnded()};s.start();
    return true
  }
  return {prepare,start,take,stopCapture,stopPlayback,release,play,recording:()=>!!recording,
    captureSettings, sampleRate:()=>audioContext?.sampleRate??null}
}
export function pcm16(rec){
  const all=new Float32Array(rec.frames);let offset=0;for(const p of rec.parts){all.set(p,offset);offset+=p.length}
  const n=Math.min(rec.max*16000,Math.floor(all.length*16000/rec.rate)),out=new ArrayBuffer(n*2),view=new DataView(out),ratio=rec.rate/16000;
  for(let i=0;i<n;i++){let start=Math.floor(i*ratio),end=Math.max(start+1,Math.floor((i+1)*ratio)),sum=0;for(let j=start;j<end&&j<all.length;j++)sum+=all[j];let x=Math.max(-1,Math.min(1,sum/(end-start)));view.setInt16(i*2,Math.round(x*32767),true)}return out
}
