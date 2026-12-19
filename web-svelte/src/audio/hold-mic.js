export function bindHoldMic(button,ops){
    let active=null;
    const listen=(name,fn)=>button.addEventListener(name,fn);
    function reset(){
      const old=active;active=null;
      if(old?.kind==="pointer"&&button.hasPointerCapture?.(old.id)){
        try{button.releasePointerCapture(old.id)}catch{}
      }
    }
    function finish(cancel){
      if(!active)return;
      reset();
      if(cancel)ops.cancel();else ops.send();
    }
    listen("pointerdown",e=>{
      if(!ops.manual()||button.disabled||active||!e.isPrimary||e.button!==0)return;
      e.preventDefault();
      active={kind:"pointer",id:e.pointerId};
      if(!ops.start()){reset();return}
      // A stable DOM node is required for capture through status renders.
      try{button.setPointerCapture(e.pointerId)}catch{finish(true)}
    });
    listen("pointerup",e=>{
      if(active?.kind==="pointer"&&active.id===e.pointerId){e.preventDefault();finish(false)}
    });
    for(const name of ["pointercancel","lostpointercapture"])listen(name,e=>{
      if(active?.kind==="pointer"&&active.id===e.pointerId)finish(true)
    });
    for(const name of ["contextmenu","selectstart","dragstart"])listen(name,e=>e.preventDefault());
    listen("keydown",e=>{
      if(!ops.manual()||![" ","Enter"].includes(e.key)||button.disabled)return;
      e.preventDefault();
      if(e.repeat||active)return;
      active={kind:"key",id:e.key};
      if(!ops.start())reset();
    });
    listen("keyup",e=>{
      if(active?.kind==="key"&&active.id===e.key){e.preventDefault();finish(false)}
    });
    listen("blur",()=>{if(active?.kind==="key")finish(true)});
    listen("click",e=>{
      if(button.disabled||active)return;
      if(!ops.manual()||e.detail===0){
        // Keyboard/assistive-technology activation without a pointer can
        // toggle. Physical manual pointer clicks never start a second clip.
        e.preventDefault();
        if(ops.recording())ops.send();else ops.start();
      }
    });
    return {reset,cancel:()=>finish(true)};
  }
