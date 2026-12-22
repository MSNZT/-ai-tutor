<script lang="ts">
import type {StudyTable} from '../../shared/protocol';
import {separateClauses} from './rich-text.js';
let {board,study=false}:{board:StudyTable;study?:boolean}=$props();
</script>

<div class="board-wrap"><table class="study-table" class:wide={board.columns.length>2} aria-label="Учебный материал">
  <thead><tr>{#each board.columns as column}<th scope="col">{column.label}</th>{/each}</tr></thead>
  <tbody>{#each board.rows as row}
    <tr>{#each row as cell,i}<td lang={board.columns[i].lang}>{study?separateClauses(cell):cell}</td>{/each}</tr>
  {/each}</tbody>
</table></div>

<style>
.board-wrap{overflow-x:auto;max-width:100%;border:1px solid var(--line);border-radius:11px;margin:12px 0 0}
.study-table{width:100%;border-collapse:collapse;table-layout:fixed;margin:0;font-size:1rem;text-align:left;overflow-wrap:anywhere}
.study-table.wide{min-width:390px}
th,td{padding:10px 9px;vertical-align:top;white-space:pre-wrap}
th{background:var(--field);font-size:.77rem;line-height:1.35;color:var(--muted);font-weight:600;border-bottom:1px solid var(--line)}
td{border-bottom:1px solid var(--line);line-height:1.4}
td[lang="en"]{font-weight:650}
tr:last-child td{border-bottom:0}
</style>
