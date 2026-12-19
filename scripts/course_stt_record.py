#!/usr/bin/env python3
"""Отдельный диагностический сбор коротких реальных реплик с телефона.

Не запускает приложение/LLM/модель, не читает профиль, не принимает аудио
без явной кнопки сохранения после прослушивания. HTTPS на частном LAN-IP
с существующим сертификатом репетитора. Закрыть Ctrl+C после завершения.
"""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import wave

from report_paths import REPORTS, resolve_report_path

ROOT=Path(__file__).resolve().parents[1]
RATE=16000
# Разные короткие слова, реальные грамматические ошибки (не исправлять),
# RU/EN questions, mixed, silence. Показанный текст — ориентир записи,
# эталон принимается только после явного прослушивания/правки человеком.
CASES=(
    ("Hello","Hello","short_en"),("Hi","Hi","short_en"),("Bye","Bye","short_en"),
    ("I","I","short_en"),("am","am","short_en"),("I'm","I'm","short_en"),
    ("Yes","Yes","short_en"),("No","No","short_en"),("Two","Two","short_en"),
    ("Three","Three","short_en"),("A","A","short_en"),("B","B","short_en"),
    ("I am Sam","I am Sam","contrast"),("Am I Sam?","I am Sam","contrast"),
    ("I'm Sam","I'm Sam","contrast"),("I is Sam","I am Sam","contrast"),
    ("I am not Sam","I am Sam","contrast"),("I am Anna","I am Sam","contrast"),
    ("She is here","She is here","contrast"),("She are here","She is here","contrast"),
    ("Can I?","Can I?","contrast"),("I can","Can I?","contrast"),
    ("Hi there","Hi there","short_en"),("Good morning","Good morning","short_en"),
    ("Привет","","short_ru"),("Да","","short_ru"),("Нет","","short_ru"),
    ("Я не знаю","","short_ru"),("Как ещё сказать?","","question_ru"),
    ("Что значит am?","","mixed"),("Почему здесь am, а не is?","","mixed"),
    ("Можно сказать I'm Sam?","","mixed"),("Повтори Hello помедленнее","","mixed"),
    ("","","noise"),("","","noise"),
)

def sha(b):return hashlib.sha256(b).hexdigest()

def dump(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    temp.replace(path)

def material(output,uid,index,pcm,transcript,*,cases=CASES):
    if not isinstance(index,int) or isinstance(index,bool) or not 0<=index<len(cases):
        raise ValueError("Invalid index")
    if len(pcm)%2 or not RATE//5*2<=len(pcm)<=RATE*10*2:raise ValueError("Invalid PCM size")
    _,target,label=cases[index]
    if not isinstance(transcript,str) or len(transcript)>400 or "\x00" in transcript:
        raise ValueError("Invalid transcript")
    transcript=transcript.strip()
    if (label=="noise")!= (not transcript):raise ValueError("Перезапиши запись: речь и фон должны соответствовать контролю.")
    ident=f"{uid}-{index:02d}"
    path=output/"audio"/(ident+".wav")
    if path.exists():raise ValueError("Этот клип уже сохранён")
    with wave.open(str(path),"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(pcm)
    return dict(id=ident,file=f"audio/{ident}.wav",sha256=sha(pcm),seconds=len(pcm)/(2*RATE),
                task="transcribe",reference=transcript,target=target,slice="live_"+label,
                group=uid,scoring="noise" if label=="noise" else "verbatim",
                source="explicitly_reviewed_phone_capture")

PAGE="""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Проверка короткой речи</title>
<style>body{font:18px system-ui;max-width:560px;margin:6vh auto;padding:16px;background:#f7f7fa;color:#172033}
button,input{font:inherit;padding:12px;margin:6px 0;width:100%;box-sizing:border-box}
button{border:1px solid #9da2af;background:white;border-radius:10px;touch-action:manipulation}
button:disabled{opacity:.5}#prompt{font-size:30px;font-weight:650}small{color:#555}audio{width:100%;margin:12px 0}</style>
<h2>Диагностика STT</h2><p id="count"></p><p id="prompt"></p><small>Произнеси именно указанную фразу, включая намеренные ошибки. Нажми «Запись», подожди «Говори», произнеси и останови запись. Прослушай и проверь фактически сказанное.</small>
<button id="record">Запись</button><audio id="play" controls hidden></audio>
<label for="transcript">Фактически произнесённый текст (при необходимости исправь)</label>
<input id="transcript" autocomplete="off" spellcheck="false">
<button id="save" disabled>Сохранить после прослушивания</button><button id="skip">Пропустить</button>
<p id="status" role="status"></p>
<script>
const $=id=>document.getElementById(id);
let queue=__QUEUE__,idx=0,ctx,stream,source,worklet,muted,parts=[],frames=0,pcm=null,url=null,recording=false,busy=false,listened=false;
function current(){return queue[idx]}
function show(){
  pcm=null;listened=false;$('save').disabled=true;$('play').hidden=true;
  if(url){URL.revokeObjectURL(url);url=null}
  $('count').textContent=(idx+1)+' / '+queue.length;
  if(!current()){$('prompt').textContent='Готово. Вернись к терминалу Mac.';$('count').textContent='Завершено';$('record').disabled=$('skip').disabled=true;return}
  $('prompt').textContent=current()[1]||'Тишина или обычный шум — не говори';
  $('transcript').value=current()[1];$('status').textContent='';
}
async function cleanup(){if(source){source.disconnect();source=null}if(worklet){worklet.disconnect();worklet=null}if(muted){muted.disconnect();muted=null}if(stream){stream.getTracks().forEach(t=>t.stop());stream=null}}
function wav(bytes){
  const out=new ArrayBuffer(44+bytes.byteLength),v=new DataView(out);
  function str(i,x){for(let j=0;j<x.length;j++)v.setUint8(i+j,x.charCodeAt(j))}
  str(0,'RIFF');v.setUint32(4,36+bytes.byteLength,true);str(8,'WAVE');str(12,'fmt ');v.setUint32(16,16,true);
  v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,16000,true);v.setUint32(28,32000,true);
  v.setUint16(32,2,true);v.setUint16(34,16,true);str(36,'data');v.setUint32(40,bytes.byteLength,true);
  new Uint8Array(out,44).set(new Uint8Array(bytes));return new Blob([out],{type:'audio/wav'})
}
async function start(){
  if(!ctx){ctx=new AudioContext();await ctx.resume();await ctx.audioWorklet.addModule('worklet.js')}
  await ctx.resume();stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}});
  source=ctx.createMediaStreamSource(stream);worklet=new AudioWorkletNode(ctx,'pcm-capture');muted=ctx.createGain();muted.gain.value=0;
  parts=[];frames=0;pcm=null;listened=false;$('play').hidden=true;$('save').disabled=true;
  worklet.port.onmessage=e=>{if(e.data==='flushed')return;parts.push(e.data);frames+=e.data.length;if(frames>=ctx.sampleRate*9&&recording&&!busy)void toggle()};
  source.connect(worklet);worklet.connect(muted);muted.connect(ctx.destination);
  recording=true;$('record').textContent='Остановить';$('skip').disabled=true;$('status').textContent='Говори';
}
async function stop(){
  await new Promise(resolve=>{let timer=setTimeout(resolve,150);const prior=worklet.port.onmessage;worklet.port.onmessage=e=>{if(e.data==='flushed'){clearTimeout(timer);resolve()}else prior(e)};worklet.port.postMessage('flush')});
  recording=false;const all=new Float32Array(frames);let off=0;for(const p of parts){all.set(p,off);off+=p.length}
  // Тот же простой ресемплер/PCM16, что и в основном Svelte-клиенте.
  const n=Math.min(160000,Math.floor(all.length*16000/ctx.sampleRate)),ratio=ctx.sampleRate/16000;
  pcm=new ArrayBuffer(n*2);const v=new DataView(pcm);
  for(let i=0;i<n;i++){let b=Math.floor(i*ratio),e=Math.max(b+1,Math.floor((i+1)*ratio)),sum=0;for(let j=b;j<e&&j<all.length;j++)sum+=all[j];v.setInt16(i*2,Math.round(Math.max(-1,Math.min(1,sum/(e-b)))*32767),true)}
  await cleanup();if(url)URL.revokeObjectURL(url);url=URL.createObjectURL(wav(pcm));$('play').src=url;$('play').hidden=false;
  $('record').textContent='Перезаписать';$('skip').disabled=false;$('status').textContent='Прослушай запись полностью.';
}
async function toggle(){if(busy||!current())return;busy=true;$('record').disabled=true;try{if(recording)await stop();else await start()}catch(e){recording=false;await cleanup();$('status').textContent='Ошибка: '+e.message;$('record').textContent='Запись';$('skip').disabled=false}finally{busy=false;$('record').disabled=false}}
$('record').onclick=toggle;
$('play').onended=()=>{listened=true;$('save').disabled=!pcm||pcm.byteLength<6400};
$('skip').onclick=()=>{if(!recording&&!busy){idx++;show()}};
$('save').onclick=async()=>{if(!listened||!pcm||busy||recording)return;busy=true;$('save').disabled=$('record').disabled=$('skip').disabled=true;
try{const meta=encodeURIComponent(JSON.stringify({index:current()[0],transcript:$('transcript').value}));const r=await fetch('save',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Review':meta},body:pcm});
 if(!r.ok)throw Error(await r.text());idx++;show()
}catch(e){$('status').textContent=e.message;$('save').disabled=false}finally{busy=false;if(current())$('record').disabled=$('skip').disabled=false}};
show();
</script>"""

def serve(host,port,cert,key,output,*,plan=None):
    cases=CASES if plan is None else tuple((r["text"],"",r["kind"]) for r in plan)
    finished=False
    if output.exists():raise ValueError("Создай новый каталог записи; существующий не перезаписывается.")
    output.mkdir(parents=True,mode=0o700);(output/"audio").mkdir(mode=0o700)
    token=secrets.token_urlsafe(24);prefix="/"+token+"/";uid=secrets.token_hex(8)
    refs=[];done=set()
    worklet=(ROOT/"web-svelte/public/pcm-worklet.js").read_bytes()
    if plan is not None:
        page=(ROOT/"scripts/stt_phonetics.html").read_text(encoding="utf-8")
        transport=(ROOT/"web-svelte/src/audio/transport.js").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()
        def log_message(self,*args):pass # не печатать приватный URL и метаданные
        def reply(self,status,data,mime="text/plain; charset=utf-8"):
            if isinstance(data,str):data=data.encode("utf-8")
            self.send_response(status);self.send_header("Content-Type",mime)
            self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(data)))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; media-src blob:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if self.path==prefix:
                queue=[(i,x[0]) for i,x in enumerate(cases) if i not in done]
                if plan is None:
                    body=PAGE.replace("__QUEUE__",json.dumps(queue,ensure_ascii=False))
                else:
                    body=page.replace("__QUEUE__",json.dumps([dict(index=i,**plan[i]) for i,_ in queue],ensure_ascii=False)).replace("__SAVED__",str(len(done)))
                self.reply(200,body,"text/html; charset=utf-8")
            elif self.path==prefix+"worklet.js":self.reply(200,worklet,"application/javascript")
            elif plan is not None and self.path==prefix+"transport.js":self.reply(200,transport,"application/javascript")
            else:self.reply(404,"Не найдено")
        def do_POST(self):
            nonlocal finished
            if self.headers.get("Origin")!=f"https://{host}:{port}":
                return self.reply(403,"Нет доступа")
            if plan is not None and self.path==prefix+"finish":
                if not refs:return self.reply(400,"Нет сохранённых записей")
                finished=True
                return self.reply(200,"OK")
            if self.path!=prefix+"save":return self.reply(403,"Нет доступа")
            try:
                from urllib.parse import unquote
                n=int(self.headers.get("Content-Length","0"))
                if not 6400<=n<=320000 or self.headers.get_content_type()!="application/octet-stream":
                    raise ValueError("Некорректная запись")
                raw=self.headers.get("X-Review","")
                if len(raw)>6000:raise ValueError("Некорректная разметка")
                m=json.loads(unquote(raw))
                keys={"index","transcript"} if plan is None else {"index","transcript","capture"}
                if not isinstance(m,dict) or set(m)!=keys or type(m["index"]) is not int or m["index"] in done or not 0<=m["index"]<len(cases):raise ValueError("Некорректный индекс или повтор записи")
                payload=self.rfile.read(n)
                if len(payload)!=n:raise ValueError("Неполная запись")
                if plan is not None:
                    capture=validate_capture_probe(m["capture"])
                    if len(capture["measurements"])!=1:raise ValueError("Требуется одна запись")
                    measurement=capture["measurements"][0]
                    if not measurement["flush_ok"] or (measurement["frames"]*RATE//capture["initial"]["context_sample_rate"])*2!=n:
                        raise ValueError("Неполная запись или неверный размер PCM")
                ref=material(output,uid,m["index"],payload,m["transcript"],cases=cases)
                if plan is not None:
                    ref.update(case_index=m["index"],capture=capture,source="reviewed_svelte_transport")
                    if not measurement["beginning_audible"]:
                        ref["scoring"]="unscored"
                refs.append(ref);done.add(m["index"])
                dump(output/"references.json",refs)
                dump(output/"blind.json",[{k:r[k] for k in ("id","file","sha256","task")} for r in refs])
                print(f"Сохранено {len(refs)}/{len(cases)}",flush=True)
                self.reply(200,"COMPLETE" if plan is not None and len(done)==len(cases) else "OK")
            except (ValueError,TypeError,KeyError,OSError) as exc:self.reply(400,str(exc)[:160])
    with HTTPServer((host,port),Handler) as server:
        server.timeout=5
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key)
        server.socket=context.wrap_socket(server.socket,server_side=True)
        print(f"Открой на телефоне в том же Wi-Fi (только для тебя):\nhttps://{host}:{port}{prefix}",flush=True)
        print("Записи остаются на Mac. После окончания Ctrl+C. Каталог:",output,flush=True)
        try:
            while not finished and len(done)<len(cases):server.handle_request()
        except KeyboardInterrupt:pass
    print(f"Сохранено {len(refs)} записей. Каталог: {output}",flush=True)
    return len(refs)

def validate_capture_probe(value):
    """Только явный whitelist чисел и флагов; ни deviceId, ни аудио, ни текст."""
    def exact(obj, keys):
        if not isinstance(obj, dict) or set(obj) != set(keys):
            raise ValueError("Некорректная структура измерений")

    def integer(v, low, high, nullable=False):
        if nullable and v is None:
            return
        if type(v) is not int or not low <= v <= high:
            raise ValueError("Некорректное числовое измерение")

    def track(t):
        exact(t, ("autoGainControl", "echoCancellation", "noiseSuppression", "sampleRate", "channelCount"))
        for k in ("autoGainControl", "echoCancellation", "noiseSuppression"):
            if t[k] is not None and type(t[k]) is not bool:
                raise ValueError("Некорректный флаг микрофона")
        integer(t["sampleRate"], 8000, 384000, True)
        integer(t["channelCount"], 1, 32, True)

    exact(value, ("initial", "measurements"))
    initial = value["initial"]
    exact(initial, ("prepare_ms", "context_sample_rate", "track"))
    integer(initial["prepare_ms"], 0, 3600000)
    integer(initial["context_sample_rate"], 8000, 384000)
    track(initial["track"])
    rows = value["measurements"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
        raise ValueError("Требуется 1–3 прослушанные записи")
    for row in rows:
        exact(row, ("track", "graph_ms", "first_chunk_ms", "first_nonzero_ms",
                    "frames", "flush_ok", "beginning_audible"))
        track(row["track"])
        for k in ("graph_ms", "first_chunk_ms"):
            integer(row[k], 0, 60000)
        integer(row["first_nonzero_ms"], 0, 60000, True)
        integer(row["frames"], 1, 10 * initial["context_sample_rate"])
        if type(row["flush_ok"]) is not bool or type(row["beginning_audible"]) is not bool:
            raise ValueError("Сначала прослушай запись и оцени начало")
    return value


def serve_probe(host, port, cert, key, output):
    """Устройство проверяется напрямую; аудио никогда не отправляется с телефона."""
    if output.exists():
        raise ValueError("Создай новый каталог диагностики; существующий не перезаписывается.")
    output.mkdir(parents=True, mode=0o700)
    token = secrets.token_urlsafe(24)
    prefix = "/" + token + "/"
    page = (ROOT / "scripts/stt_capture_probe.html").read_bytes()
    transport = (ROOT / "web-svelte/src/audio/transport.js").read_bytes()
    worklet = (ROOT / "web-svelte/public/pcm-worklet.js").read_bytes()
    done = False

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()

        def log_message(self, *args):
            pass

        def reply(self, status, data, mime="text/plain; charset=utf-8"):
            if isinstance(data, str):
                data = data.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; media-src blob:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == prefix:
                self.reply(200, page, "text/html; charset=utf-8")
            elif self.path == prefix + "worklet.js":
                self.reply(200, worklet, "application/javascript")
            elif self.path == prefix + "transport.js":
                self.reply(200, transport, "application/javascript")
            else:
                self.reply(404, "Не найдено")

        def do_POST(self):
            nonlocal done
            if (done or self.path != prefix + "probe" or
                    self.headers.get("Origin") != f"https://{host}:{port}"):
                return self.reply(403, "Нет доступа")
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 1 <= n <= 8192 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Некорректный отчёт")
                raw = self.rfile.read(n)
                if len(raw) != n:
                    raise ValueError("Неполный отчёт")
                value = validate_capture_probe(json.loads(raw))
                dump(output / "capture.json", dict(**value,
                     limits=["Использован тот же transport.js, что в Svelte, но без жестов и серверного урока.",
                             "graph_ms — время запуска уже готового графа, не создание нового.",
                             "Первые PCM-чанки измеряются на UI thread; это не точное время ADC.",
                             "Первый ненулевой блок может быть фоном, не началом речи.",
                             "Оценка сохранности начала субъективна; аудио не отправлялось."]))
                done = True
                self.reply(200, "OK")
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.reply(400, str(exc)[:160])

    with HTTPServer((host, port), Handler) as server:
        server.timeout = 5
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        print(f"Открой на телефоне в том же Wi-Fi:\nhttps://{host}:{port}{prefix}", flush=True)
        print("На Mac сохраняются только численные параметры захвата. Ctrl+C — выход.", flush=True)
        try:
            while not done:
                server.handle_request()
        except KeyboardInterrupt:
            pass
    if done:
        print("Передай:", output / "capture.json", flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host")
    p.add_argument("--port",type=int,default=8444)
    p.add_argument("--output",type=Path)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--capture-probe",action="store_true",help="Только настройки/тайминги микрофона, без отправки звука")
    mode.add_argument("--phonetic-pairs",action="store_true",help="Короткие фонетические пары; запись и затем штатный Qwen")
    a=p.parse_args()
    if not 1024<=a.port<=65535:p.error("Порт должен быть в диапазоне 1024–65535")
    host=a.host
    if not host:
        host=subprocess.check_output(["ipconfig","getifaddr","en0"],text=True).strip()
    address=ipaddress.ip_address(host)
    if address.version!=4 or not address.is_private or address.is_loopback or address.is_unspecified:
        p.error("Укажи Wi-Fi IPv4 Mac, не публичный адрес")
    cert=ROOT/"data/lan-tls"/f"lan-{host}.pem";key=ROOT/"data/lan-tls"/f"lan-{host}-key.pem"
    if not cert.is_file() or not key.is_file():p.error("Сначала запусти обычное приложение, чтобы подготовить доверенный сертификат LAN.")
    output=resolve_report_path(a.output or REPORTS/("stt-phonetics-v1" if a.phonetic_pairs else "stt-capture-probe-v2" if a.capture_probe else "stt-phone-panel-v1"))
    if a.phonetic_pairs:
        os.umask(0o077)
        from course_stt_phonetics import PLAN, evaluate
        if serve(host,a.port,cert,key,output,plan=PLAN):evaluate(output)
    else:
        (serve_probe if a.capture_probe else serve)(host,a.port,cert,key,output)
if __name__=="__main__":main()
