<script lang="ts">
import {onMount} from 'svelte';
import type {SessionController} from './controller.svelte.js';
import type {Preferences} from '../../shared/protocol';
import Icon from '../../shared/Icon.svelte';
import {bindHoldMic} from '../../audio/hold-mic.js';
import {replyOptions} from './presentation.js';
let {session,prefs}:{session:SessionController;prefs:Preferences}=$props();
let mic:HTMLButtonElement;let hold:ReturnType<typeof bindHoldMic>|undefined;
let ready=$derived(session.running&&!session.controlPending&&session.request?.kind==='remote_capture'&&session.phase!=='paused'&&replyOptions(session.request,session.replyMode).mode==='voice');
let compact=$derived(!!session.request&&(!['remote_capture','remote_playback','start'].includes(session.request.kind)||replyOptions(session.request,session.replyMode).mode==='text')&&!session.recording);
let caption=$derived(session.sending?'Отправляю…':session.recording?(prefs.manual_send?'Отпусти для отправки':'Нажми для отправки'):ready?(prefs.manual_send?'Удерживай и говори':'Нажми и говори'):session.phase==='paused'?'Пауза':session.phase==='loading'?'Подготовка…':session.phase==='recognizing'?'Распознаю речь…':session.phase==='thinking'?'Обдумываю ответ…':session.phase==='confirming'?'Проверка распознавания':session.request?.kind==='remote_playback'||session.phase==='speaking'?'Репетитор говорит':'Подготовка ответа…');
$effect(()=>{if(!session.recording)hold?.reset()});
onMount(()=>{hold=bindHoldMic(mic,{manual:()=>prefs.manual_send,recording:()=>session.recording,start:()=>session.capture(),send:()=>session.sendRecording(),cancel:()=>session.cancelCapture()});const blur=()=>hold?.cancel();window.addEventListener('blur',blur);return()=>{hold?.cancel();window.removeEventListener('blur',blur)}});
</script>
<footer class="lesson-dock" hidden={compact} aria-label="Запись голоса">
<button bind:this={mic} class:recording={session.recording} class="dock-mic" aria-label={caption} disabled={!ready||session.sending}><Icon name="mic" size={26}/><span>{caption}</span></button>
<button class="dock-cancel" hidden={!session.recording} disabled={session.sending} onclick={()=>session.cancelCapture()}>Отмена</button>
</footer>
