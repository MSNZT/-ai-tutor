/* The tutor requires the Mac. Never persist lessons, transcripts, API or
   tokens in CacheStorage, or serve an old build from a service worker. */
const offline = () => new Response(`<!doctype html><html lang="ru"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Tutor — нет связи</title><style>body{margin:0;background:#f6f7fb;color:#202336;font:16px system-ui;display:grid;min-height:100vh;place-items:center}main{max-width:380px;padding:24px}a{display:inline-block;background:#5144c9;color:white;padding:13px 20px;border-radius:12px;text-decoration:none}</style></head>
<body><main><h1>Нет связи с Mac</h1><p>Проверь Wi-Fi и запущен ли AI Tutor на Mac. Занятия и распознавание требуют подключения к нему.</p><a href="/ui/">Подключиться снова</a></main></body></html>`, {
  status:503,headers:{"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store"}
});
self.addEventListener("install",event=>event.waitUntil(self.skipWaiting()));
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("fetch",event=>{
  const request=event.request,url=new URL(request.url);
  // Only UI navigation. API, media, scripts and POSTs go straight to network.
  if(request.method!=="GET"||request.mode!=="navigate"||url.origin!==self.location.origin||
     !["/ui/","/ui/index.html"].includes(url.pathname))return;
  event.respondWith(fetch(request,{cache:"no-store"}).catch(offline));
});
