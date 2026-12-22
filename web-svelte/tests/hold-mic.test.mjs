"use strict";
import assert from "node:assert/strict";
import test from "node:test";
import {bindHoldMic,microphoneReadyCaption,microphoneActiveCaption} from "../src/audio/hold-mic.js";
function fixture(manual=true){
  const events={},calls=[];let captured=null,recording=false,allowed=true;
  const b={disabled:false,addEventListener:(k,fn)=>events[k]=fn,
    setPointerCapture:id=>captured=id,hasPointerCapture:id=>captured===id,
    releasePointerCapture:id=>{captured=null;events.lostpointercapture({pointerId:id})}};
  const c=bindHoldMic(b,{manual:()=>manual,recording:()=>recording,start:()=>{
    if(!allowed)return false;calls.push("start");recording=true;return true},
    send:()=>{calls.push("send");recording=false},cancel:()=>{calls.push("cancel");recording=false}});
  const fire=(k,extra={})=>events[k]({pointerId:1,isPrimary:true,button:0,detail:1,preventDefault(){},...extra});
  return {calls,b,c,fire,deny:()=>allowed=false};
}
test("отпускание отправляет ровно один раз",()=>{
 const f=fixture();f.fire("pointerdown");f.fire("pointerup");f.fire("click");
 assert.deepEqual(f.calls,["start","send"]);
});
test("pointercancel отменяет",()=>{
 const f=fixture();f.fire("pointerdown");f.fire("pointercancel");f.fire("pointerup");
 assert.deepEqual(f.calls,["start","cancel"]);
});
test("потеря захвата отменяет",()=>{
 const f=fixture();f.fire("pointerdown");f.fire("lostpointercapture");f.fire("click");
 assert.deepEqual(f.calls,["start","cancel"]);
});
test("второй pointer не влияет",()=>{
 const f=fixture();f.fire("pointerdown");f.fire("pointerup",{pointerId:2});f.fire("pointerdown",{pointerId:2,isPrimary:false});f.fire("pointerup");
 assert.deepEqual(f.calls,["start","send"]);
});
test("disabled и отказ не начинают запись",()=>{
 const f=fixture();f.b.disabled=true;f.fire("pointerdown");assert.deepEqual(f.calls,[]);
 f.b.disabled=false;f.deny();f.fire("pointerdown");f.fire("pointerup");assert.deepEqual(f.calls,[]);
});
test("клавиша и повторное нажатие",()=>{
 const f=fixture();f.fire("keydown",{key:" "});f.fire("keydown",{key:" ",repeat:true});f.fire("keyup",{key:" "});
 assert.deepEqual(f.calls,["start","send"]);
});
test("reset не отправляет",()=>{
 const f=fixture();f.fire("pointerdown");f.c.reset();f.fire("pointerup");assert.deepEqual(f.calls,["start"]);
});
test("автоматический режим переключает",()=>{
 const f=fixture(false);f.fire("pointerdown");f.fire("pointerup");f.fire("click");f.fire("click");
 assert.deepEqual(f.calls,["start","send"]);
});
test("доступность: click без pointer",()=>{
 const f=fixture();f.fire("click",{detail:0});f.fire("click",{detail:0});assert.deepEqual(f.calls,["start","send"]);
});
test("свайп вверх закрепляет: отпускание и click не отправляют",()=>{
 const f=fixture();f.fire("pointerdown",{clientY:100});f.fire("pointermove",{clientY:30});f.fire("pointerup",{clientY:30});f.fire("click");
 assert.deepEqual(f.calls,["start"]);
 f.fire("pointerdown",{clientY:100});f.fire("pointerup",{clientY:100});f.fire("click");
 assert.deepEqual(f.calls,["start","send"]);
});
test("свайп вниз отменяет вместо отправки",()=>{
 const f=fixture();f.fire("pointerdown",{clientY:100});f.fire("pointermove",{clientY:135});f.fire("pointerup",{clientY:135});f.fire("click");
 assert.deepEqual(f.calls,["start","cancel"]);
});
test("возврат пальца к кнопке снимает отмену",()=>{
 const f=fixture();f.fire("pointerdown",{clientY:100});f.fire("pointermove",{clientY:135});f.fire("pointermove",{clientY:100});f.fire("pointerup",{clientY:100});f.fire("click");
 assert.deepEqual(f.calls,["start","send"]);
});
test("закреплённую запись можно отменить отдельно",()=>{
 const f=fixture();f.fire("pointerdown",{clientY:100});f.fire("pointermove",{clientY:30});f.fire("pointerup",{clientY:30});f.fire("click");f.c.cancel();
 assert.deepEqual(f.calls,["start","cancel"]);
});
test("прерывание жеста закрепления отменяет запись",()=>{
 const f=fixture();f.fire("pointerdown",{clientY:100});f.fire("pointermove",{clientY:30});f.fire("pointercancel");f.fire("pointerup",{clientY:30});
 assert.deepEqual(f.calls,["start","cancel"]);
});


test("auto tap and release does not send before the second tap",()=>{
  const f=fixture(false);
  f.fire("pointerdown");f.fire("pointerup");
  assert.deepEqual(f.calls,[]);
  f.fire("click");assert.deepEqual(f.calls,["start"]);
  f.fire("pointerdown");f.fire("pointerup");
  assert.deepEqual(f.calls,["start"]);
  f.fire("click");assert.deepEqual(f.calls,["start","send"]);
  assert.equal(microphoneReadyCaption(false),"Нажми и говори");
  assert.match(microphoneActiveCaption(false,"locked",true),/пауз/);
  assert.equal(microphoneReadyCaption(true),"Удерживай и говори");
  assert.equal(microphoneActiveCaption(true,"holding",false),"Отпусти для отправки")
});
