<script lang="ts">
import {onMount} from 'svelte';
import type {SessionController} from './controller.svelte.js';
import type {Preferences} from '../../shared/protocol';
import Icon from '../../shared/Icon.svelte';
import {bindHoldMic} from '../../audio/hold-mic.js';
import {replyOptions} from './presentation.js';
let {session,prefs}:{session:SessionController;prefs:Preferences}=$props();
let mic:HTMLButtonElement;let hold:ReturnType<typeof bindHoldMic>|undefined;
let gesture=$state('idle');
let ready=$derived(session.running&&!session.controlPending&&session.request?.kind==='remote_capture'&&session.phase!=='paused'&&replyOptions(session.request,session.replyMode).mode==='voice');
let compact=$derived(!!session.request&&(!['remote_capture','remote_playback','start'].includes(session.request.kind)||replyOptions(session.request,session.replyMode).mode==='text')&&!session.recording);
let locked=$derived(session.recording&&gesture==='locked');
let caption=$derived(session.sending?'Отправляю…':session.recording?(gesture==='cancel'?'Отпусти для отмены':locked?'Идёт запись · нажми для отправки':'Отпусти для отправки'):ready?(prefs.manual_send?'Удерживай и говори':'Нажми и говори'):session.phase==='paused'?'Пауза':session.phase==='loading'?'Подготовка…':session.phase==='recognizing'?'Распознаю речь…':session.phase==='thinking'?'Обдумываю ответ…':session.phase==='confirming'?'Проверка распознавания':session.request?.kind==='remote_playback'||session.phase==='speaking'?'Репетитор говорит':'Подготовка ответа…');
$effect(()=>{if(!session.recording){hold?.reset();gesture='idle'}});
onMount(()=>{hold=bindHoldMic(mic,{manual:()=>prefs.manual_send,recording:()=>session.recording,start:()=>session.capture(),send:()=>session.sendRecording(),cancel:()=>session.cancelCapture(),state:(value:string)=>gesture=value,viewportHeight:()=>window.innerHeight});const blur=()=>hold?.cancel();window.addEventListener('blur',blur);return()=>{hold?.cancel();window.removeEventListener('blur',blur)}});
</script>
<footer class="lesson-dock" hidden={compact} aria-label="Запись голоса">
<div class="record-controls">
  <div class="record-side">{#if locked}<button class="dock-cancel" disabled={session.sending} onclick={()=>hold?.cancel()}>Отмена</button>{:else if session.recording&&prefs.manual_send}<span class:armed={gesture==='cancel'}>↓ Отмена</span>{:else if ready&&!session.sending}
    <select class="capture-language" bind:value={session.captureLanguage} aria-label="Язык распознавания" title="Авто — русский и английский; EN — английская речь; RU — русская речь">
      <option value="auto">Авто</option><option value="en">EN</option><option value="ru">RU</option>
    </select>{/if}</div>
  <button bind:this={mic} class:recording={session.recording} class:cancel-armed={gesture==='cancel'} class="dock-mic" aria-label={locked?'Отправить запись':caption} disabled={!ready||session.sending}><Icon name={locked?'send':'mic'} size={28}/></button>
  <div class="record-side">{#if locked}<span class="lock-status"><Icon name="lock" size={17}/> Закреплена</span>{:else if session.recording&&prefs.manual_send}<span>↑ Закрепить</span>{/if}</div>
</div>
<div class="record-caption" aria-live="polite">{caption}</div>
</footer>
