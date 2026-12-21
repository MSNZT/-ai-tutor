<script lang="ts">
import type {Assembly} from '../../shared/protocol';
import {validSelection,toggleTile,assemblySubmission} from './assembly.js';
let {exercise,selected,change,submit,disabled}:{exercise:Assembly;selected:number[];change:(ids:number[])=>void;submit:(value:string)=>void;disabled:boolean}=$props();
let current=$derived(validSelection(exercise.tiles,selected));
let chosen=$derived(current.map(id=>exercise.tiles.find(t=>t.id===id)!));
let submission=$derived(assemblySubmission(exercise.tiles,current));
</script>

<section class="assembly" aria-label="Сборка фразы">
  <p>{exercise.prompt}</p>
  <div class="sentence" role="group" aria-label="Собранная фраза">
    {#if !chosen.length}<span>Выбирай слова по порядку</span>{/if}
    {#each chosen as tile (tile.id)}
      <button class="tile selected" lang="en" aria-label={'Убрать '+tile.text} {disabled} onclick={()=>change(toggleTile(exercise.tiles,current,tile.id))}>{tile.text}</button>
    {/each}
  </div>
  <div class="tiles" role="group" aria-label="Доступные слова">
    {#each exercise.tiles as tile (tile.id)}
      <button class="tile" lang="en" disabled={disabled||current.includes(tile.id)} onclick={()=>change(toggleTile(exercise.tiles,current,tile.id))}>{tile.text}</button>
    {/each}
  </div>
  <div class="actions">
    <button class="text-button" disabled={disabled||!current.length} onclick={()=>change([])}>Очистить</button>
    <button class="primary" disabled={disabled||submission===null} onclick={()=>{if(submission!==null)submit(submission)}}>Проверить</button>
  </div>
</section>
<style>
.assembly{display:grid;gap:10px;padding:14px;background:var(--panel);border:1px solid var(--line);border-radius:16px;min-width:0}
.assembly p{margin:0;font-weight:650;line-height:1.45}
.sentence,.tiles{display:flex;flex-wrap:wrap;gap:6px;min-width:0;align-items:center}
.sentence{min-height:60px;border-bottom:2px solid var(--line);padding:4px 0 8px}
.sentence span{font-size:.85rem;color:var(--muted)}
.tile{min-height:44px;padding:8px 12px;font-weight:600;max-width:100%;word-break:normal;overflow-wrap:anywhere}
.selected{border-color:var(--accent);color:var(--accent)}
.actions{display:flex;justify-content:space-between;gap:8px;align-items:center}
</style>
