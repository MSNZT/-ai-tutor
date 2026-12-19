import { mount } from 'svelte';
import App from './App.svelte';
import './shared/styles.css';
import {initInstall} from './shared/install';
initInstall();
mount(App,{target:document.getElementById('app')!});

// Vite development deliberately does not install a persistent worker.
if(import.meta.env.PROD&&window.isSecureContext&&"serviceWorker" in navigator){
  void navigator.serviceWorker.register(import.meta.env.BASE_URL+"service-worker.js",{scope:import.meta.env.BASE_URL}).catch(console.warn);
}
