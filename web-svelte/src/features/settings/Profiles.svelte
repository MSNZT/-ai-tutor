<script lang="ts">
import type {AppModel} from '../../app.svelte.js';
import ProfileMemory from './ProfileMemory.svelte';
import Placement from './Placement.svelte';
let {app}:{app:AppModel}=$props();
let name=$state('');let level=$state('');let editing=$state<string|null>(null);let rename=$state('');let method=$state<'manual'|'placement'|null>(null);
let levels=$derived(app.dashboard?.available_levels||['A0']);
let onboarding=$derived(!app.profileChosen||!app.dashboard?.profile);
const descriptions:Record<string,string>={A0:'С нуля',A1:'Начальный',A2:'Базовый',B1:'Средний',B2:'Выше среднего',C1:'Продвинутый'};
</script>
<h1>{onboarding?'Начнём учиться':'Профили'}</h1>
{#if onboarding}<p>Создай учебный профиль или продолжи с существующим.</p>{/if}
{#each app.dashboard?.profiles||[] as p (p.id)}
<section class="card">
<h2>{p.name}</h2><small>Английский · {p.study_level}</small>
{#if onboarding}<button class="primary wide" disabled={app.busy} onclick={()=>app.profileAction('select',p.id)}>Продолжить</button>
{:else}
{#if app.dashboard?.profile===p.id}<select class="field" aria-label="Учебный уровень" value={p.study_level} disabled={app.busy} onchange={e=>app.profileAction('set_level',p.id,undefined,e.currentTarget.value)}>{#each levels as l}<option value={l} disabled={app.dashboard?.pending_a0_check===true&&l!=='A0'}>{l}</option>{/each}</select>{#if app.dashboard?.pending_a0_check}<p>Смена уровня доступна после завершения или пропуска открытой независимой проверки A0. На A0 можно вернуться сейчас.</p>{/if}<ProfileMemory {app} profileId={p.id} preferredName={p.preferred_name}/>{/if}
<button class="wide" disabled={app.busy} onclick={()=>app.profileAction(app.dashboard?.profile===p.id?'logout':'select',p.id)}>{app.dashboard?.profile===p.id?'Выйти':'Выбрать'}</button>
<button class="wide" onclick={()=>{editing=editing===p.id?null:p.id;rename=p.name}}>Переименовать</button>
{#if editing===p.id}<input class="field" aria-label="Имя профиля" maxlength="60" bind:value={rename}/><button class="wide" disabled={app.busy||!rename.trim()} onclick={async()=>{await app.profileAction('rename',p.id,rename);editing=null}}>Сохранить имя</button>{/if}
<button class="wide danger" disabled={app.busy} onclick={()=>{if(confirm('Удалить профиль и его учебный прогресс?'))void app.profileAction('delete',p.id)}}>Удалить</button>
{/if}
</section>
{/each}
<section class="card">
<h2>Новый профиль</h2>
{#if method==='placement'}<Placement {app} choose={l=>{level=levels.includes(l)?l:'A0';method='manual'}} cancel={()=>method='manual'}/>
{:else}<input class="field" aria-label="Имя нового профиля" placeholder="Как тебя зовут?" maxlength="60" bind:value={name}/>
{#if method===null}
<p>С какого уровня начнём?</p><button class="primary wide" onclick={()=>method='manual'}>Выбрать уровень</button><button class="wide" onclick={()=>method='placement'}>Определить уровень</button>
{:else}
<select class="field" aria-label="Уровень нового профиля" bind:value={level}><option value="" disabled>Выбери уровень</option>{#each levels as l}<option value={l}>{l} — {descriptions[l]||l}</option>{/each}</select><button class="primary wide" disabled={app.busy||!name.trim()||!level} onclick={()=>app.profileAction('create',undefined,name,level)}>Создать профиль</button><button class="wide" onclick={()=>method='placement'}>Определить уровень</button>
{/if}{/if}
</section>
