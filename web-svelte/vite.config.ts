import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
export default defineConfig({ plugins:[svelte()],base:'/ui/',build:{target:'es2022',assetsDir:'assets',sourcemap:false},server:{proxy:{'/api':{target:'https://127.0.0.1:8443',secure:false}}} });
