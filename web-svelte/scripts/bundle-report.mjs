import {readdir,readFile} from 'node:fs/promises';
import {gzipSync} from 'node:zlib';
const root=new URL('../dist/',import.meta.url);
const assets=(await readdir(new URL('assets/',root))).filter(x=>/\.(js|css)$/.test(x));
let bytes=0,gzip=0;
const names=['index.html','pcm-worklet.js',...assets.map(x=>'assets/'+x)];
for(const name of names){const b=await readFile(new URL(name,root));bytes+=b.length;gzip+=gzipSync(b).length}
console.log(JSON.stringify({svelte:{files:names.length,bytes,gzip},note:'Размер сборки без аудио и API. HTTPS-сервер передаёт несжатые файлы.'},null,2));
