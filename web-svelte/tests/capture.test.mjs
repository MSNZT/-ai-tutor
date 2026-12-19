import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {createAudio} from '../src/audio/transport.js';

function processor(managed){
  const events=[];
  let P;
  vm.runInNewContext(readFileSync(new URL('../public/pcm-worklet.js',import.meta.url),'utf8'),{
    AudioWorkletProcessor:class{constructor(){this.port={postMessage:m=>events.push(m)}}},
    registerProcessor:(_,c)=>P=c
  });
  const p=new P({processorOptions:{managedCapture:managed}});
  return {p,events,command:data=>p.port.onmessage({data}),run:(n,value)=>p.process([[new Float32Array(n).fill(value)]])}
}
test('управляемый worklet не буферизует до arm, отбрасывает отмену и не смешивает ходы',()=>{
  const {events,command,run}=processor(true);
  run(128,.9);
  assert.deepEqual(events.map(x=>x.type),['ready']);
  command({type:'arm',id:1,maxFrames:4096});
  run(100,.5);
  command({type:'abort',id:1});
  run(1024,.9);
  command({type:'arm',id:2,maxFrames:1100});
  run(1024,.2);run(128,.2);
  command({type:'flush',id:1}); // stale
  command({type:'flush',id:2});
  const chunks=events.filter(x=>x.type==='chunk');
  assert.deepEqual(chunks.map(x=>x.id),[2,2]);
  assert.deepEqual(chunks.map(x=>x.seq),[0,1]);
  assert.deepEqual(chunks.map(x=>x.data.length),[1024,76]);
  assert.ok(chunks.every(x=>[...x.data].every(v=>Math.abs(v-.2)<1e-6)));
  const ack=events.find(x=>x.type==='flushed');
  assert.equal(ack.frames,1100);assert.equal(ack.chunks,2);
  run(1024,.8);assert.equal(events.filter(x=>x.type==='chunk').length,2)
});
test('прежний изолированный рекордер сохраняет хвост',()=>{
  const {events,command,run}=processor(false);
  run(20,.1);command('flush');
  assert.equal(events[0].length,20);assert.equal(events[1],'flushed')
});

function fixture(t){
  const descriptors=new Map(['window','navigator','AudioWorkletNode'].map(k=>[k,Object.getOwnPropertyDescriptor(globalThis,k)]));
  const track={enabled:true,readyState:'live',stop(){this.readyState='ended'},getSettings(){return {noiseSuppression:true,deviceId:'not included'}}};
  const stream={getTracks:()=>[track],getAudioTracks:()=>[track]};
  let nodeCount=0,node,mode='ok';
  const unit=()=>({connect(){},disconnect(){}});
  class Context{
    state='running';sampleRate=16000;
    audioWorklet={addModule:async()=>{}};
    destination={};resume=async()=>{};
    createMediaStreamSource=unit;
    createGain=()=>({...unit(),gain:{value:1}});
  }
  class Node{
    constructor(_,__,opts){assert.equal(opts.processorOptions.managedCapture,true);node=this;nodeCount++;this.frames=0;this.next=0;
      this.port={onmessage:null,postMessage:m=>{
        if(m.type==='arm'){this.id=m.id;this.frames=0;this.next=0}
        if(m.type==='flush')this.emit({type:'flushed',id:m.id,frames:this.frames+(mode==='bad'?1:0),chunks:this.next})
      }}
    }
    emit(data){this.port.onmessage?.({data})}
    connect(){queueMicrotask(()=>this.emit({type:'ready'}))}
    disconnect(){}
    chunk(data,id=this.id,seq=this.next){
      if(id===this.id){this.frames+=data.length;this.next++}
      this.emit({type:'chunk',id,seq,data})
    }
  }
  for(const [k,value] of Object.entries({window:{isSecureContext:true,AudioContext:Context},navigator:{mediaDevices:{getUserMedia:async()=>stream}},AudioWorkletNode:Node}))
    Object.defineProperty(globalThis,k,{configurable:true,writable:true,value});
  t.after(()=>{for(const [k,v] of descriptors){if(v)Object.defineProperty(globalThis,k,v);else delete globalThis[k]}});
  const errors=[],changes=[],audio=createAudio((...a)=>changes.push(a),e=>errors.push(e),{workletUrl:'worklet.js'});
  t.after(()=>audio.release());
  return {audio,track,errors,changes,count:()=>nodeCount,node:()=>node,setMode:v=>{mode=v}}
}
const request=id=>({id,max_seconds:4,auto_send:true,silence_ms:50});
test('подготовка графа один раз, тихие ручные записи, stale chunks после отмены',async t=>{
  const f=fixture(t);
  await f.audio.prepare();
  assert.equal(f.count(),1);assert.equal(f.track.enabled,false);
  assert.equal(f.audio.captureSettings().deviceId,undefined);
  assert.equal(f.audio.start(request(1),5,true,()=>assert.fail('VAD остановил ручную запись')),true);
  assert.equal(f.track.enabled,true);
  const first=f.node().id;
  f.node().chunk(new Float32Array(400).fill(.001));
  f.audio.stopCapture();assert.equal(f.track.enabled,false);
  assert.equal(f.audio.start(request(2),5,true,()=>assert.fail('VAD остановил ручную запись')),true);
  f.node().chunk(new Float32Array(99).fill(.8),first,1);
  f.node().chunk(new Float32Array(1700).fill(.001));
  const rec=await f.audio.take();
  assert.equal(rec.id,2);assert.equal(rec.frames,1700);assert.equal(rec.flushOk,true);
  assert.equal(f.track.enabled,false);assert.equal(f.count(),1);assert.equal(f.errors.length,0)
});
test('несовпадающий ACK не отправляет неполную запись',async t=>{
  const f=fixture(t);await f.audio.prepare();
  f.audio.start(request(1),1,true,()=>{});
  f.node().chunk(new Float32Array(1700));
  f.setMode('bad');
  assert.equal(await f.audio.take(),null);
  assert.equal(f.track.enabled,false);assert.match(f.errors[0],/целиком/);
  assert.equal(f.audio.recording(),false)
});
