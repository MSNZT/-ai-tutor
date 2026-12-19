<script lang="ts">
import type {AppModel} from '../../app.svelte.js';
import {message} from '../session/controller.svelte.js';
type Question={id:string;prompt:string;options:string[]};
let {app,choose,cancel}:{app:AppModel;choose:(level:string)=>void;cancel:()=>void}=$props();
let questions=$state<Question[]>([]),answers=$state<Record<string,number>>({}),index=$state(0),result=$state(''),busy=$state(false),error=$state('');
let current=$derived(questions[index]);
async function begin(){busy=true;error='';try{const data=await app.api.json<{questions:Question[]}>('/api/placement');questions=data.questions;answers={};index=0}catch(e){error=message(e)}finally{busy=false}}
async function answer(value:number){if(!current||busy)return;answers={...answers,[current.id]:value};if(index+1<questions.length){index++;return}busy=true;error='';try{const data=await app.api.json<{level:string}>('/api/placement',{method:'POST',body:{answers}});result=data.level}catch(e){error=message(e)}finally{busy=false}}
</script>
{#if result}
<h2>Рекомендуем начать с {result}</h2><p>Это предварительная рекомендация по письменным заданиям. Она не оценивает произношение, аудирование и свободную речь.</p><button class="primary wide" onclick={()=>choose(result)}>Выбрать {result}</button>
{:else if current}
<small>Вопрос {index+1} из {questions.length}</small><progress max={questions.length} value={index} aria-label="Прогресс проверки"></progress>
<h2>{current.prompt}</h2>{#each current.options as option,i}<button class="wide choice" disabled={busy} onclick={()=>answer(i)}>{option}</button>{/each}<button class="wide" disabled={busy} onclick={()=>answer(-1)}>Не знаю</button>
{:else}
<h2>Определить стартовый уровень</h2><p>15 коротких вопросов на чтение и грамматику. После проверки можно принять рекомендацию или выбрать другой уровень.</p><button class="primary wide" disabled={busy} onclick={begin}>{busy?'Загружаем…':'Начать проверку'}</button>
{/if}
{#if error}<p role="alert">{error}</p>{/if}
<button class="wide" disabled={busy} onclick={cancel}>Выбрать уровень вручную</button>
