<script lang="ts">
import {onMount} from "svelte";
import RichText from "./RichText.svelte";
let end:HTMLDivElement;
onMount(()=>end.scrollIntoView({block:"end"}));
let {turns,diagnostic=false}:{turns:{role:string;text:string}[];diagnostic?:boolean}=$props();
</script>
{#if !turns.length}<p>Реплик пока нет.</p>{/if}
{#each turns as t}<div class:you={t.role!=='Репетитор'} class="bubble"><small>{t.role}</small>{#if t.role==='Репетитор'&&!diagnostic}<RichText text={t.text}/>{:else}<div>{t.text}</div>{/if}</div>{/each}
<div bind:this={end}></div>
