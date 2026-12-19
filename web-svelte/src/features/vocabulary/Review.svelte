<script lang="ts">
import type {AppModel} from '../../app.svelte.js';
let {app}:{app:AppModel}=$props();
let card=$derived(app.review?.card);
function formatDue(value:string|undefined|null){if(!value)return '';const date=new Date(value);return date.toDateString()===new Date().toDateString()?date.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'}):date.toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}
let nextDue=$derived(formatDue(app.review?.next_due_at));
</script>
<div class="review-layout">
<div class="review-toolbar"><button class="text-button" onclick={()=>app.navigate('words')}>‹ Словарь</button>{#if app.review?.due!==undefined}<small>К повторению: {app.review.due}</small>{/if}</div>
<h1>Повторение слов</h1>
{#if app.review?.last_review}<p class="review-previous"><strong>{app.review.last_review.expression}</strong> — {app.review.last_review.translation}</p>{/if}
{#if card}
<section class="card review-card">
  <small>{card.direction==='recognition'?'Вспомни перевод':'Вспомни по-английски'}</small>
  <h2>{card.prompt}</h2>
  {#if card.revealed}<div class="review-answer">{card.answer}</div>{/if}
  <div class="review-actions">
    <button class="primary" disabled={app.busy} onclick={()=>app.reviewAction('rate',card?.id,'good')}>Помню</button>
    <button disabled={app.busy} onclick={()=>app.reviewAction('rate',card?.id,'again')}>Не помню</button>
    {#if !card.revealed}<button class="review-reveal" disabled={app.busy} onclick={()=>app.reviewAction('reveal',card?.id)}>{card.direction==='recognition'?'Показать перевод':'Показать английский вариант'}</button>{/if}
  </div>
  <button class="review-skip" disabled={app.busy} onclick={()=>app.reviewAction('skip',card?.id)}>Отложить на 10 минут</button>
</section>
{:else}
<section class="card review-card"><h2>Пока всё</h2><p>{app.review?.message||'Нет карточек к повторению.'}{#if nextDue} Следующее повторение: {nextDue}.{/if}</p><button class="primary" disabled={app.busy} onclick={()=>app.reviewAction('next')}>Обновить очередь</button></section>
{/if}
</div>
