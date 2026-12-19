<script lang="ts">
  import type {AppModel} from '../../app.svelte.js';
  let {app, profileId, preferredName}:{app:AppModel;profileId:string;preferredName?:string|null}=$props();
  let facts=$derived(app.dashboard?.profile===profileId ? app.dashboard.memory||[] : []);
</script>

<details class="memory">
  <summary>Что обо мне помнит репетитор · {facts.length+(preferredName?1:0)}</summary>
  {#if !facts.length&&!preferredName}<p>Пока ничего. Можно попросить репетитора запомнить что-то о тебе прямо во время беседы.</p>{/if}
  {#if preferredName}
    <div class="fact"><span>Обращение: {preferredName}</span>
      <button class="danger" disabled={app.busy} onclick={()=>app.profileAction('address_name',profileId,'')}>Забыть</button>
    </div>
  {/if}
  {#each facts as fact (fact.id)}
    <div class="fact">
      <div>{fact.text}<small>{fact.share_cloud?'Разрешено использовать в облачных ответах':'Хранится на Mac'}</small></div>
      <button class="danger" aria-label={'Забыть: '+fact.text} disabled={app.busy}
        onclick={()=>{if(confirm('Забыть этот факт?'))void app.memoryAction('memory_delete',profileId,{fact_id:fact.id})}}>Забыть</button>
    </div>
  {/each}
  <p>Память изменяется в разговоре. Здесь можно только посмотреть и удалить сохранённые сведения.</p>
</details>
<style>
  .memory{margin:12px 0;padding:12px 0;border-top:1px solid #8884;border-bottom:1px solid #8884}
  summary{cursor:pointer;font-weight:600;min-height:32px}
  .memory p{font-size:.875rem;line-height:1.45}
  .fact{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid #8883;overflow-wrap:anywhere}
  .fact div,.fact span{min-width:0}
  .fact small{display:block}
  button{flex:none;min-height:44px;padding:8px 12px}
</style>
