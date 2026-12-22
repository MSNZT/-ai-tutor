<script lang="ts">
import {onMount} from 'svelte';
import type {AppModel} from '../../app.svelte.js';
import type {PronunciationCatalog} from '../../shared/protocol';
let {app}:{app:AppModel}=$props();
let catalog=$state.raw<PronunciationCatalog|null>(null);
let loading=$state(false);let error=$state('');
async function load(){
  const profile=app.dashboard?.profile;
  if(!profile||loading)return;
  loading=true;error='';
  try{
    const data=await app.api.json<PronunciationCatalog>('/api/pronunciation',{method:'POST',body:{profile_id:profile}});
    if(app.dashboard?.profile===profile&&app.page==='pronunciation')catalog=data;
  }catch(e){error=e instanceof Error?e.message:String(e)}
  finally{loading=false}
}
onMount(()=>{void load()});
function start(id:string){void app.start('pronunciation',{pronunciation_unit:id})}
</script>
<h1>Произношение</h1>
<p>Послушай английский образец и повтори вслух. Можно слушать снова. Микрофон и оценка произношения не нужны.</p>
{#if loading}<p>Загружаем тренировки…</p>
{:else if error}<section class="card"><p>{error}</p><button class="wide" onclick={load}>Повторить запрос</button></section>
{:else if catalog}
<small>Озвучка синтезируется на Mac. Это тренировка, а не проверенная запись носителя.</small>
{#each ['A0','A1','A2'] as level}
  <h2 class="section-label">{level}</h2>
  {#each catalog.units.filter(u=>u.level===level) as unit (unit.id)}
    <section class="card">
      <h3>{unit.title}</h3>
      {#if catalog.pending?.unit===unit.id}<small>Не завершена · можно повторить с начала</small>
      {:else if unit.review_due}<small>Можно повторить сегодня</small>
      {:else if unit.practice_count}<small>Тренировок: {unit.practice_count}</small>
      {:else if catalog.recommended_unit===unit.id}<small>Рекомендуем начать здесь</small>{/if}
      <button class="wide" class:primary={catalog.recommended_unit===unit.id||catalog.pending?.unit===unit.id}
        disabled={app.session.starting} onclick={()=>start(unit.id)}>{app.session.starting?'Подключаем озвучку…':unit.practice_count?'Повторить':'Начать'}</button>
    </section>
  {/each}
{/each}
{/if}
