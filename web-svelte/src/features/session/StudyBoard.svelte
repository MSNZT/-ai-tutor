<script lang="ts">
import type {StudyTable} from '../../shared/protocol';
let {board}:{board:StudyTable}=$props();
</script>

<table class="study-table" aria-label="Учебный материал">
  <thead><tr>{#each board.columns as column}<th scope="col">{column.label}</th>{/each}</tr></thead>
  <tbody>{#each board.rows as row}
    <tr>{#each row as cell,i}<td lang={board.columns[i].lang}>{cell}</td>{/each}</tr>
  {/each}</tbody>
</table>

<style>
.study-table{width:100%;border-collapse:collapse;table-layout:fixed;margin:12px 0 0;font-size:1rem;text-align:left;overflow-wrap:anywhere}
th,td{padding:10px 6px;vertical-align:top}
th{font-size:.77rem;line-height:1.35;color:var(--muted);font-weight:600;border-bottom:1px solid var(--line)}
td{border-bottom:1px solid var(--line);line-height:1.4}
td[lang="en"]{font-weight:650}
tr:last-child td{border-bottom:0}
</style>
