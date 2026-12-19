/* Managed mode is armed explicitly for one turn. The default retains the
 * isolated legacy panel recorder protocol (one node per recording). */
class PCMProcessor extends AudioWorkletProcessor {
  constructor(options){
    super();
    this.managed=options?.processorOptions?.managedCapture===true;
    this.buf=new Float32Array(1024);
    this.pos=0;
    this.active=null;
    this.closed=false;
    this.ready=false;
    this.port.onmessage=e=>this.command(e.data);
  }
  command(msg){
    if(!this.managed){
      if(msg==="flush"){
        this.closed=true;
        this.emitChunk();
        this.port.postMessage("flushed");
      }
      return;
    }
    if(msg?.type==="arm"){
      // A late arm must never replace a currently active capture.
      if(this.active||!Number.isSafeInteger(msg.id)||!Number.isSafeInteger(msg.maxFrames)||msg.maxFrames<=0)return;
      this.pos=0;
      this.active={id:msg.id,frames:0,chunks:0,max:msg.maxFrames,limited:false};
      return;
    }
    const a=this.active;
    if(!a||msg?.id!==a.id)return;
    if(msg.type==="abort"){
      this.active=null;this.pos=0;this.buf.fill(0);
    }else if(msg.type==="flush"){
      this.emitChunk();
      this.active=null;
      this.port.postMessage({type:"flushed",id:a.id,frames:a.frames,chunks:a.chunks});
    }
  }
  emitChunk(){
    if(!this.pos)return;
    const data=this.pos===this.buf.length?this.buf:this.buf.slice(0,this.pos);
    if(this.managed){
      const a=this.active;
      if(a)this.port.postMessage({type:"chunk",id:a.id,seq:a.chunks++,data},[data.buffer]);
    }else this.port.postMessage(data,[data.buffer]);
    this.buf=new Float32Array(1024);this.pos=0;
  }
  process(inputs){
    if(this.managed&&!this.ready){
      this.ready=true;
      this.port.postMessage({type:"ready"});
    }
    const ch=inputs[0]?.[0], a=this.active;
    if(!ch||this.closed||(this.managed&&!a))return true;
    const length=this.managed?Math.min(ch.length,a.max-a.frames):ch.length;
    for(let i=0;i<length;i++){
      this.buf[this.pos++]=ch[i];
      if(this.managed)a.frames++;
      if(this.pos===this.buf.length)this.emitChunk();
    }
    if(this.managed&&a.frames>=a.max&&!a.limited){
      a.limited=true;
      this.emitChunk();
      this.port.postMessage({type:"limit",id:a.id});
    }
    return true;
  }
}
registerProcessor("pcm-capture",PCMProcessor);
