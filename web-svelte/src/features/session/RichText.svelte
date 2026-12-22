<script lang="ts">
import {richText,type TextMode} from './rich-text.js';
let {text,mode='tutor'}:{text:string;mode?:TextMode}=$props();
let blocks=$derived(richText(text,mode));
</script>

<div class="rich-text">
{#each blocks as block}
  {#if block.kind==='paragraph'}
    <p>{block.text}</p>
  {:else if block.kind==='list'}
    {#if block.start===null}
      <ul>{#each block.items as item}<li>{item}</li>{/each}</ul>
    {:else}
      <ol start={block.start}>{#each block.items as item}<li>{item}</li>{/each}</ol>
    {/if}
  {:else}
    <div class="table-wrap">
      <table aria-label="Учебные соответствия">
        {#if block.headers.length}
          <thead><tr>{#each block.headers as header}<th scope="col">{header}</th>{/each}</tr></thead>
        {/if}
        <tbody>
          {#each block.rows as row}
            <tr>{#each row as cell,i}<td lang={block.languages[i]}>{cell}</td>{/each}</tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
{/each}
</div>

<style>
.rich-text{display:flex;flex-direction:column;gap:.65em;min-width:0;white-space:normal;overflow-wrap:anywhere}
p{margin:0;white-space:pre-wrap}
ul,ol{margin:0;padding-inline-start:1.5em}
li+li{margin-top:.35em}
.table-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:11px;max-width:100%}
table{width:100%;border-collapse:collapse;table-layout:fixed;text-align:start;font-size:.94em;line-height:1.4;color:var(--ink);font-weight:400}
th,td{padding:9px 10px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}
th{background:var(--field);color:var(--muted);font-size:.77em;font-weight:650}
td{border-top:1px solid var(--line)}
tbody:first-child tr:first-child td{border-top:0}
td:first-child{width:44%;font-weight:600}
td[lang="en"]{font-weight:650}
</style>
