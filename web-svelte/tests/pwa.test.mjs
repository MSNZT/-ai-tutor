import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const read=name=>readFileSync(new URL('../public/'+name,import.meta.url));
test('PWA scoped to UI; manifest and icons exist',()=>{
  const manifest=JSON.parse(read('manifest.webmanifest'));
  assert.equal(manifest.scope,'/ui/');
  assert.equal(manifest.start_url,'/ui/');
  assert.equal(manifest.display,'standalone');
  for(const entry of manifest.icons){
    const data=read(entry.src);
    assert.deepEqual([...data.subarray(0,8)],[137,80,78,71,13,10,26,10]);
    const size=Number(entry.sizes.split('x')[0]);
    assert.equal(data.readUInt32BE(16),size);assert.equal(data.readUInt32BE(20),size);
  }
});
test('service worker never intercepts credentials, API, audio or POST',async()=>{
  const handlers={};
  let calls=0;
  vm.runInNewContext(read('service-worker.js').toString(),{
    self:{location:{origin:'https://mac.local'},addEventListener:(name,fn)=>handlers[name]=fn},
    URL,Response,fetch:async()=>{calls++;throw Error('offline')}
  });
  const simulate=(path,method='GET',mode='navigate')=>{
    let result;handlers.fetch({request:{url:'https://mac.local'+path,method,mode},respondWith:p=>result=p});return result;
  };
  for(const path of ['/api/dashboard','/api/audio/1','/ui/assets/main.js','/ui/pcm-worklet.js']){
    assert.equal(simulate(path),undefined)
  }
  assert.equal(simulate('/ui/','POST'),undefined);
  assert.equal(simulate('/ui/','GET','cors'),undefined);
  const offline=await simulate('/ui/');
  assert.equal(offline.status,503);assert.match(await offline.text(),/Нет связи с Mac/);
  assert.equal(calls,1);
});
