<script lang="ts">
import type {SessionController} from './controller.svelte.js';
import Reply from './Reply.svelte';
import StudyBoard from './StudyBoard.svelte';
import Transcript from './Transcript.svelte';
let {session,historyOpen,showText,closeHistory}:{session:SessionController;historyOpen:boolean;showText:boolean;closeHistory:()=>void}=$props();
const normalize=(value:string)=>value.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu,'').replace(/\s+/g,' ').trim();
const includes=(a:string,b:string)=>!!normalize(b)&&(' '+normalize(a)+' ').includes(' '+normalize(b)+' ');
let prompt=$derived(session.prompt||(!session.currentTutor?session.lessonLines.join('\n'):''));
let cue=$derived(session.stimulus);
let spoken=$derived(session.notice||session.currentTutor||session.feedback);
let extra=$derived(spoken&&!includes(prompt,spoken)&&!includes(cue,spoken)?spoken:'');

</script>
{#if session.openingAudio}
<section class="lesson-stage" aria-live="polite">
  <h1>{session.phase==='paused'?'Занятие на паузе':'Загрузка урока…'}</h1>
  {#if session.request?.kind==='provider_error'}{#key session.generation+':'+session.request.id}<Reply {session} request={session.request} draft={session.draft} questions={session.questions}/>{/key}{/if}
</section>
{:else if historyOpen}
<section class="lesson-history"><div class="history-heading"><h1>Разговор</h1><button onclick={closeHistory}>К заданию</button></div><Transcript turns={session.turns}/></section>
{:else}
<div class="lesson-stage">
{#if session.pronunciation}<small>Слушай и повторяй · без оценки</small>{/if}
{#if session.replaying}<small>Повторение · прогресс не меняется</small>{/if}
{#if session.diagnostic}<small>Самостоятельно, без подсказок. Повтор аудио или возврат к открытому заданию не считается свежей попыткой.</small>{/if}
{#if prompt||cue||extra||session.board}
<section class="lesson-content">
{#if prompt}<p class="lesson-instruction">{prompt}</p>{/if}
{#if session.board}{#if session.assemblyOpen}<details class="lesson-help"><summary>Посмотреть образец</summary><StudyBoard board={session.board}/></details>{:else}<StudyBoard board={session.board}/>{/if}{:else if cue&&!includes(prompt,cue)}<p class="lesson-cue">{cue}</p>{/if}
{#if !showText&&extra&&(session.notice||!prompt)}<p class="lesson-utterance">{extra}</p>{/if}
{#if session.currentLearner&&showText}<p class="learner-utterance">{session.currentLearner}</p>{/if}
{#if showText&&extra}<p class="lesson-utterance">{extra}</p>{/if}
</section>
{:else}<p class="lesson-utterance">Готовимся к занятию…</p>{/if}
{#if session.pronunciation&&session.request?.kind==='remote_playback'}<p aria-live="polite">Воспроизводим образец…</p>{/if}
{#if session.request&&!['remote_playback','start'].includes(session.request.kind)}{#key session.generation+':'+session.request.id}<Reply {session} request={session.request} draft={session.draft} questions={session.questions}/>{/key}{/if}
</div>
{/if}

<style>
.lesson-cue { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
