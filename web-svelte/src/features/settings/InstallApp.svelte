<script lang="ts">
import {installApp,installPrompt,installed} from '../../shared/install';
let error=$state(false);
async function request(){
  if(!$installPrompt)return;
  try{await installApp($installPrompt)}catch{error=true}
}
</script>
{#if !$installed}
<section class="card">
  <h2>Приложение на телефоне</h2>
  {#if $installPrompt}
    <button class="primary wide" onclick={request}>Установить AI Tutor</button>
  {:else}
    <p>Chrome: меню → Установить приложение. Safari на iPhone: Поделиться → На экран «Домой».</p>
  {/if}
  {#if error}<p>Не удалось открыть установку. Используй меню браузера.</p>{/if}
  <small>Для занятий по-прежнему нужен Mac и соединение с ним.</small>
</section>
{/if}
