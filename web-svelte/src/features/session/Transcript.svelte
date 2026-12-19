<script lang="ts">
import {onMount} from "svelte";
let end:HTMLDivElement;
onMount(()=>end.scrollIntoView({block:"end"}));
let {turns}:{turns:{role:string;text:string}[]}=$props();
</script>
{#if !turns.length}<p>Реплик пока нет.</p>{/if}
{#each turns as t}<div class:you={t.role!=='Репетитор'} class="bubble"><small>{t.role}</small><div>{t.text}</div></div>{/each}
<div bind:this={end}></div>
