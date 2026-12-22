<script lang="ts">
import type {SessionController} from './controller.svelte.js';
import Reply from './Reply.svelte';
import StudyBoard from './StudyBoard.svelte';
import Transcript from './Transcript.svelte';
import RichText from './RichText.svelte';
import {containsPublicText,visibleTutorMessages} from './presentation.js';
let {session,historyOpen,showText,closeHistory}:{session:SessionController;historyOpen:boolean;showText:boolean;closeHistory:()=>void}=$props();
let prompt=$derived(session.prompt||(!session.currentTutor?session.lessonLines.join('\n'):''));
let cue=$derived(session.stimulus);
let extra=$derived(visibleTutorMessages({prompt,cue,messages:session.tutorMessages,notice:session.notice,feedback:session.feedback,showText}));

</script>
{#if session.openingAudio}
<section class="lesson-stage" aria-live="polite">
  <h1>{session.phase==='paused'?'Занятие на паузе':'Загрузка урока…'}</h1>
  {#if session.request?.kind==='provider_error'}{#key session.generation+':'+session.request.id}<Reply {session} request={session.request} draft={session.draft} questions={session.questions}/>{/key}{/if}
</section>
{:else if historyOpen}
<section class="lesson-history"><div class="history-heading"><h1>Разговор</h1><button onclick={closeHistory}>К заданию</button></div><Transcript turns={session.turns} diagnostic={session.diagnostic}/></section>
{:else}
<div class="lesson-stage">
{#if session.pronunciation}<small>Слушай и повторяй · без оценки</small>{/if}
{#if session.replaying}<small>Повторение · прогресс не меняется</small>{/if}
{#if session.diagnostic}<small>Самостоятельно, без подсказок. Повтор аудио или возврат к открытому заданию не считается свежей попыткой.</small>{/if}
{#if prompt||cue||extra.length||session.board||session.currentLearner&&showText}
<section class="lesson-content">
{#if prompt}<div class="lesson-instruction"><RichText text={prompt} mode={session.diagnostic?'literal':'instruction'}/></div>{/if}
{#if session.board}{#if session.assemblyOpen}<details class="lesson-help"><summary>Посмотреть образец</summary><StudyBoard board={session.board} study={!session.diagnostic&&session.stimulusFormat==='study'}/></details>{:else}<StudyBoard board={session.board} study={!session.diagnostic&&session.stimulusFormat==='study'}/>{/if}{:else if cue&&!containsPublicText(prompt,cue)}<div class="lesson-cue" class:study-cue={session.stimulusFormat==='study'}><RichText text={cue} mode={session.diagnostic?'literal':session.stimulusFormat}/></div>{/if}
{#if session.currentLearner&&showText}<p class="learner-utterance">{session.currentLearner}</p>{/if}
{#if extra.length}<div class="lesson-utterance tutor-explanation">
  {#each extra as message}<RichText text={message} mode={session.diagnostic?'literal':'tutor'}/>{/each}
</div>{/if}
</section>
{:else}<p class="lesson-utterance">Готовимся к занятию…</p>{/if}
{#if session.pronunciation&&session.request?.kind==='remote_playback'}<p aria-live="polite">Воспроизводим образец…</p>{/if}
{#if session.request&&!['remote_playback','start'].includes(session.request.kind)}{#key session.generation+':'+session.request.id}<Reply {session} request={session.request} draft={session.draft} questions={session.questions}/>{/key}{/if}
</div>
{/if}

<style>
.lesson-cue { white-space: pre-wrap; overflow-wrap: anywhere; }
.study-cue{font-size:clamp(17px,4.5vw,20px);color:var(--ink);font-weight:400}
.tutor-explanation{display:flex;flex-direction:column;gap:.65em}
.learner-utterance{white-space:pre-wrap}
</style>
