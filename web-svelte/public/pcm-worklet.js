class PCMProcessor extends AudioWorkletProcessor {
  constructor(){super();this.buf=new Float32Array(1024);this.pos=0;this.closed=false;this.port.onmessage=e=>{if(e.data==="flush"){this.closed=true;if(this.pos){const tail=this.buf.slice(0,this.pos);this.port.postMessage(tail,[tail.buffer]);this.pos=0}this.port.postMessage("flushed")}}}
  process(inputs){
    const ch=inputs[0]?.[0];if(this.closed||!ch)return true;
    for(let i=0;i<ch.length;i++){this.buf[this.pos++]=ch[i];if(this.pos===this.buf.length){const data=this.buf;this.port.postMessage(data,[data.buffer]);this.buf=new Float32Array(1024);this.pos=0}}
    return true
  }
}
registerProcessor("pcm-capture",PCMProcessor);
