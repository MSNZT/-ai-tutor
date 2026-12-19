import {writable} from 'svelte/store';

type InstallPrompt=Event & {prompt:()=>Promise<void>;userChoice:Promise<{outcome:string}>};
export const installPrompt=writable<InstallPrompt|null>(null);
export const installed=writable(false);

export function initInstall(){
  installed.set(window.matchMedia('(display-mode: standalone)').matches||
    (navigator as Navigator & {standalone?:boolean}).standalone===true);
  window.addEventListener('beforeinstallprompt',(event)=>{
    event.preventDefault();
    installPrompt.set(event as InstallPrompt);
  });
  window.addEventListener('appinstalled',()=>{installed.set(true);installPrompt.set(null)});
}

export async function installApp(event:InstallPrompt){
  // The prompt must be invoked synchronously from the user's click.
  try{await event.prompt();await event.userChoice}finally{installPrompt.set(null)}
}
