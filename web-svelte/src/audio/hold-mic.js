/* Pointer capture is independent from reactive renders. Up locks, down cancels
 * on release; once locked, only a new activation sends the audio. */
export function bindHoldMic(button,ops){
    let active=null,locked=false,ignoreClick=false,state="idle";
    const listen=(name,fn)=>button.addEventListener(name,fn);
    function show(next){if(state!==next){state=next;ops.state?.(next)}}
    function release(){
      const old=active;active=null;
      if(old?.kind==="pointer"&&button.hasPointerCapture?.(old.id)){
        try{button.releasePointerCapture(old.id)}catch{}
      }
    }
    function reset(){release();locked=false;show("idle")}
    function finish(cancel){
      if(!active&&!locked)return;
      reset();
      if(cancel)ops.cancel();else ops.send();
    }
    function gesture(e){
      if(active?.kind!=="pointer"||active.id!==e.pointerId||locked)return;
      const dy=(e.clientY??active.y)-active.y,dx=(e.clientX??active.x)-active.x;
      // The control is near the bottom of a phone screen: reserve a much
      // smaller downward travel while requiring a deliberate upward swipe.
      if(dy<=-56&&-dy>Math.abs(dx)*.8){locked=true;show("locked")}
      else if(dy>=active.cancelDistance&&dy>Math.abs(dx)*.8)show("cancel");
      else show("holding");
    }
    listen("pointerdown",e=>{
      if(!ops.manual()||button.disabled||active||!e.isPrimary||e.button!==0)return;
      if(locked){ignoreClick=false;return}
      e.preventDefault();ignoreClick=true;
      const y=e.clientY??0,viewport=ops.viewportHeight?.();
      const cancelDistance=Number.isFinite(viewport)?Math.max(14,Math.min(28,viewport-y-6)):28;
      active={kind:"pointer",id:e.pointerId,x:e.clientX??0,y,cancelDistance};
      if(!ops.start()){reset();return}
      show("holding");
      try{button.setPointerCapture(e.pointerId)}catch{finish(true)}
    });
    listen("pointermove",e=>{if(active?.kind==="pointer"&&active.id===e.pointerId){e.preventDefault();gesture(e)}});
    listen("pointerup",e=>{
      if(active?.kind!=="pointer"||active.id!==e.pointerId)return;
      e.preventDefault();gesture(e);
      if(locked){release();return}
      finish(state==="cancel");
    });
    for(const name of ["pointercancel","lostpointercapture"])listen(name,e=>{
      if(active?.kind==="pointer"&&active.id===e.pointerId)finish(true)
    });
    for(const name of ["contextmenu","selectstart","dragstart"])listen(name,e=>e.preventDefault());
    listen("keydown",e=>{
      if(!ops.manual()||![" ","Enter"].includes(e.key)||button.disabled||locked)return;
      e.preventDefault();
      if(e.repeat||active)return;
      active={kind:"key",id:e.key};
      if(!ops.start())reset();else show("holding");
    });
    listen("keyup",e=>{
      if(active?.kind==="key"&&active.id===e.key){e.preventDefault();finish(false)}
    });
    listen("blur",()=>{if(active?.kind==="key")finish(true)});
    listen("click",e=>{
      if(button.disabled||active)return;
      if(e.detail!==0&&ignoreClick){ignoreClick=false;return}
      if(locked||!ops.manual()||e.detail===0){
        e.preventDefault();
        if(ops.recording()){reset();ops.send()}
        else if(ops.start()){locked=true;show("locked")}
      }
    });
    return {reset,cancel:()=>finish(true)};
  }


// Auto mode starts by click (not pointerdown) and either taps again or
// sends on silence. Manual mode sends on release, with swipe gestures.
export function microphoneReadyCaption(manual){
  return manual?"Удерживай и говори":"Нажми и говори"
}
export function microphoneActiveCaption(manual,gesture,locked){
  if(gesture==="cancel")return "Отпусти для отмены";
  if(!manual)return "Говори · нажми для отправки или дождись паузы";
  return locked?"Идёт запись · нажми для отправки":"Отпусти для отправки"
}
