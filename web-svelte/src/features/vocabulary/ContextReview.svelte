<script lang="ts">
import type {AppModel} from '../../app.svelte.js';
let {app}:{app:AppModel}=$props();
let review=$derived(app.contextReview);
let card=$derived(review?.card);
let answer=$state('');
let nextDue=$derived(review?.next_due_at?new Date(review.next_due_at).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'');
async function submit(id:string){
    if(await app.contextAction('answer',id,answer.trim()))answer='';
}
async function skip(id:string){
    if(await app.contextAction('skip',id))answer='';
}
async function next(){
    if(await app.contextAction('next'))answer='';
}
</script>

<div class="review-layout">
    <div class="review-toolbar">
        <button class="text-button" onclick={()=>app.navigate('words')}>‹ Словарь</button>
        {#if review}<small>К повторению: {review.due}</small>{/if}
    </div>
    <h1>Вспомни в контексте</h1>
    {#if card}
        <form class="card review-card context-card" onsubmit={e=>{e.preventDefault();if(card)void submit(card.id)}}>
            <small>{card.level} · Письменная практика</small>
            {#if review?.feedback?.status==='invalid_input'}<p role="status">{review.message}</p>{/if}
            <h2>{card.prompt}</h2>
            <input class="field" aria-label="Английское выражение" lang="en" autocomplete="off" autocapitalize="off" spellcheck={false} maxlength="300" bind:value={answer} disabled={app.busy}/>
            <button type="submit" class="primary" disabled={app.busy||!answer.trim()}>Проверить</button>
            <button type="button" class="review-skip" disabled={app.busy} onclick={()=>{if(card)void skip(card.id)}}>Пропустить</button>
            <button type="button" class="text-button" disabled={app.busy} onclick={()=>next()}>Обновить задание</button>
        </form>
    {:else}
        <section class="card review-card">
            {#if review?.feedback}
                <div role="status">
                    <h2>{review.feedback.status==='recalled'?'Верно!':review.feedback.status==='skipped'?'Отложено':'Целевое выражение'}</h2>
                    {#if review.feedback.reference}<div class="review-answer" lang="en">{review.feedback.reference}</div>{/if}
                    {#if review.feedback.status==='not_confirmed'}<p>Другой ответ тоже может подходить по смыслу. Здесь тренируем конкретное выражение.</p>{:else if review.feedback.status==='skipped'}<p>Пропуск не считается ошибкой.</p>{/if}
                </div>
            {:else}<h2>{review?.total?'Пока всё':'Нет контекстных заданий'}</h2>{/if}
            <p>{review?.message}{#if !review?.due&&nextDue} Следующее повторение: {nextDue}.{/if}</p>
            <button class="primary" disabled={app.busy} onclick={()=>next()}>{review?.due?'Следующее задание':'Обновить очередь'}</button>
            <button class="text-button" onclick={()=>app.navigate('words')}>Вернуться в словарь</button>
        </section>
    {/if}
</div>
