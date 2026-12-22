"use strict";
import test from "node:test";
import assert from "node:assert/strict";
import {createAudio} from "../src/audio/transport.js";

function fixture(t){
  const calls=[];
  let resolveDecode;
  const decoding=new Promise(resolve=>{resolveDecode=resolve});
  const old=globalThis.window;
  const context={
    destination:{},
    resume:async()=>{},
    decodeAudioData:()=>{calls.push("decode");return decoding},
    createBufferSource:()=>({
      buffer:null,onended:null,connect(){},
      start(){calls.push("start")},stop(){calls.push("stop")}
    })
  };
  globalThis.window={AudioContext:class {constructor(){return context}}};
  t.after(()=>{if(old===undefined)delete globalThis.window;else globalThis.window=old});
  return {audio:createAudio(()=>{},()=>{}),calls,resolveDecode}
}

test("first audio readiness requires completed decode and source start",async t=>{
  const f=fixture(t);
  await f.audio.prepare(false);
  let done=false;
  const playing=f.audio.play(new ArrayBuffer(16),()=>true,()=>{}).then(value=>{done=true;return value});
  assert.deepEqual(f.calls,["decode"]);
  assert.equal(done,false);
  f.resolveDecode({duration:1});
  assert.equal(await playing,true);
  assert.deepEqual(f.calls,["decode","start"]);
  f.audio.release()
});

test("stale playback or empty decoded audio cannot unlock opening",async t=>{
  const f=fixture(t);
  await f.audio.prepare(false);
  let current=true;
  const playing=f.audio.play(new ArrayBuffer(16),()=>current,()=>{});
  current=false;f.resolveDecode({duration:1});
  assert.equal(await playing,false);
  assert.deepEqual(f.calls,["decode"]);
  f.audio.release()
});

test("empty decoded audio is rejected before source start",async t=>{
  const f=fixture(t);
  await f.audio.prepare(false);
  const playing=f.audio.play(new ArrayBuffer(16),()=>true,()=>{});
  f.resolveDecode({duration:0});
  await assert.rejects(playing,/Пустое аудио/);
  assert.deepEqual(f.calls,["decode"]);
  f.audio.release()
});
