#!/usr/bin/env python3
"""Один Qwen: проверка гипотезы разбиения смешанной речи, не runtime.

Сегменты выбираются только по PCM. Эталоны и ключи доступны только метрикам.
Не имитируем доказанную потоковую задержку: границы здесь выбираются на всей записи.
"""
import argparse
from collections import defaultdict
import os
from pathlib import Path

from course_stt_codeswitch import (OUT as SYNTHETIC, decode_model, read_wav, score,
                                  sources, versions)
from course_stt_whisper_codeswitch import panel
from course_stt_signal_context import DEFAULT_PRIOR, frozen
from course_stt_quality import atomic, file_sha, get, production_pcm, rank, tokens, scripts, score as quality_score
from course_qwen_smoke import read_audio
from course_qwen_runtime import RATE, REPO, REVISION, VERSIONS, supported_course_script
from report_paths import REPORTS, resolve_report_path

OUT = REPORTS / "stt-switch-segments-v1"
PAIR = {"LATIN", "CYRILLIC"}
MAX_SECONDS = 12
FRAME = RATE // 50
# Не утверждаем, что низкая энергия — граница языка или фонемы.
MIN_PART = 35  # 700 мс, включая тишину
SHIFT = 3      # 60 мс по обе стороны выбранной границы
MAX_CUTS = 2


def boundaries(pcm):
    """До двух низкоэнергетических внутренних границ, без пропуска сэмплов."""
    import numpy as np
    n = len(pcm) // FRAME
    if n < 2 * (MIN_PART + SHIFT) or len(pcm) > MAX_SECONDS * RATE:
        return []
    rms = np.sqrt(np.mean(pcm[:n*FRAME].reshape(n, FRAME)**2, axis=1))
    high = float(np.quantile(rms, .85))
    if high < .003:
        return []
    # Искать только внутри реальной активности с обеих сторон. Никакого LID.
    candidates = []
    for i in range(MIN_PART+SHIFT, n-MIN_PART-SHIFT+1):
        local = float(np.mean(rms[i-SHIFT:i+SHIFT+1]))
        if local > .40 * high:
            continue
        left, right = rms[i-MIN_PART:i-SHIFT], rms[i+SHIFT:i+MIN_PART]
        if max(left, default=0) < .35*high or max(right, default=0) < .35*high:
            continue
        candidates.append((local, i))
    selected = []
    for _, i in sorted(candidates):
        if all(abs(i-j) >= MIN_PART+2*SHIFT for j in selected):
            selected.append(i)
            if len(selected) == MAX_CUTS:
                break
    return selected  # сначала наиболее выраженная граница


def partitions(pcm):
    peak = boundaries(pcm)
    # Две близкие, но НЕ одинаковые нарезки; одна или две границы.
    result = []
    for n in range(1, len(peak)+1):
        for shift in (-SHIFT, SHIFT):
            result.append(tuple([0, *sorted((i+shift)*FRAME for i in peak[:n]), len(pcm)]))
    return result


def same_words(left, right):
    return tokens(left)==tokens(right)


def anchored_switch(base, candidate):
    """Консервативный кандидат: только смена письменности в одном участке.

    Совпадение декодирований не является доказательством истинной речи.
    Не исправляем грамматику в той же письменности и не выбираем по эталону.
    """
    if not base or not candidate or scripts(candidate) != PAIR or not supported_course_script(candidate):
        return False
    a, b = tokens(base), tokens(candidate)
    if a==b:
        return False
    start = 0
    while start < min(len(a),len(b)) and a[start]==b[start]:
        start += 1
    end = 0
    while end < min(len(a),len(b))-start and a[-end-1]==b[-end-1]:
        end += 1
    old, new = a[start:len(a)-end], b[start:len(b)-end]
    if start+end < 2 or not old or not new or abs(len(old)-len(new)) > 2:
        return False
    old_scripts, new_scripts = scripts(' '.join(old)), scripts(' '.join(new))
    # Принимаем только локальную замену одной письменности на другую.
    # Числа/смешанные токены внутри изменяемого фрагмента исключаем.
    if len(old_scripts)!=1 or len(new_scripts)!=1 or old_scripts==new_scripts:
        return False
    return all(scripts(w)==old_scripts for w in old) and all(scripts(w)==new_scripts for w in new)


def replay(audio, decode):
    import numpy as np
    pcm, flat = production_pcm(audio)
    memo = {}
    def run(a,b):
        if (a,b) not in memo:
            x = pcm[a:b]
            if flat or not len(x) or x.min()==x.max():
                row = dict(text='',output='',neutral_text='',error=None,retry=0,ms=0.)
            else:
                row = decode(np.pad(x,(1600,1600)), 'baseline')
            if row['error']:
                raise RuntimeError('Технический сбой Qwen: '+str(row['error']))
            memo[a,b] = row
        return memo[a,b]
    baseline = run(0,len(pcm))
    base = baseline['output']
    trials, agreed = [], []
    # Не превращаем шум/неподдержанную речь в новые слова.
    bounds = partitions(pcm) if tokens(base) and supported_course_script(base) else []
    for cuts in bounds:
        parts = [run(a,b) for a,b in zip(cuts,cuts[1:])]
        merged = ' '.join(r['output'].strip() for r in parts) if all(tokens(r['output']) for r in parts) else ''
        trials.append(dict(cuts_ms=[round(x*1000/RATE) for x in cuts[1:-1]],
                           output=merged, eligible=anchored_switch(base,merged)))
    for i in range(0,len(trials),2):
        a,b = trials[i:i+2]
        if a['eligible'] and b['eligible'] and same_words(a['output'],b['output']):
            agreed.append(a['output'])
    # При конфликте разных разбиений не выбираем "самую правильную" гипотезу.
    chosen = agreed[0] if agreed and all(same_words(agreed[0],x) for x in agreed) else base
    return dict(flat=flat,baseline=baseline, candidate=dict(baseline,output=chosen,text=chosen) if not same_words(base,chosen) else dict(baseline),
                trials=trials, changed=not same_words(base,chosen),
                calls=len(memo), compute_ms=round(sum(r['ms'] for r in memo.values()),3))


def prepare(synthetic, prior):
    syn, identity, _ = panel(synthetic)
    jobs = []
    for r in syn:
        jobs.append(dict(id='syn-'+r['id'], group='synthetic_mixed' if r['group'] not in ('en','ru','noise') else 'synthetic_'+r['group'],
                         reference=r['script'], correction=r['unwanted_correction'], target='',
                         pcm=read_wav(synthetic/'audio'/(r['id']+'.wav'), r['wav_sha256']),
                         old=r['variants']['qwen-baseline']['output']))
    manifest, previous = frozen(prior)
    # Все дословные смешанные клипы; proxy отдельно, ограничены по SHA-рангу.
    groups = defaultdict(list)
    for r in manifest['records']:
        kind = r['scoring']; pair = scripts(r['reference'])
        if kind=='verbatim' and pair==PAIR:
            group='human_mixed'
        elif kind=='proxy' and pair==PAIR:
            group='proxy_mixed'
        elif kind=='noise':
            group='human_noise'
        elif kind=='verbatim' and r['subset']=='live' and len(pair)==1:
            group='human_live_control'
        elif kind=='verbatim' and r['subset']=='holdout' and len(pair)==1:
            group='human_'+next(iter(pair)).lower()
        else:
            continue
        if 0 < float(r['seconds']) <= MAX_SECONDS:
            groups[group].append(r)
    caps={'proxy_mixed':16,'human_latin':8,'human_cyrillic':8}
    for group, rows in sorted(groups.items()):
        for r in sorted(rows,key=lambda x:rank(x['id']))[:caps.get(group,len(rows))]:
            jobs.append(dict(id='human-'+r['id'],group=group,reference=r['reference'],
                             correction=None,target=r['target'],
                             pcm=read_audio(Path(r['path']),r['sha256']),
                             old=None, quality_ref=r, quality_old=previous[r['id']]['scores']['baseline']))
    if not groups.get('human_mixed'):
        print('ВНИМАНИЕ: нет дословных смешанных человеческих клипов до 12 с; допуска нет.',flush=True)
    return jobs,dict(synthetic=identity,prior=file_sha(prior/'share.json'),
                     manifest=file_sha(prior/'manifest.LOCAL.json'),ids=[j['id'] for j in jobs],
                     code=sources((Path(__file__).name,'course_stt_codeswitch.py','course_stt_quality.py',
                                   'course_stt_signal_context.py','course_stt_whisper_codeswitch.py',
                                   'course_qwen_runtime.py','qwen_language_mask.py')))


def measure(job, row):
    m = score(job['reference'],job['correction'],row)
    actual, target, hyp = tokens(job['reference']),tokens(job['target']),tokens(row['output'])
    m['false_accept'] = bool(target and actual!=target and hyp==target)
    return m


def check_baseline(job, result):
    row=result['baseline']
    if job['old'] is not None:
        return same_words(job['old'],row['output'])
    r=job['quality_ref']; old=job['quality_old']
    # Сравниваем прежние метрики тем же кодом, включая цифры и шум.
    current=quality_score(r,dict(language=None,changes=0) | row |
                          dict(gain=1.,pad=0 if result['flat'] else 1600))
    return all(current[k]==old[k] for k in ('words','edits','exact','proxy_words','proxy_edits',
                                            'false_accept','noise_output'))


def summary(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[r['group']].append(r)
    out={}
    for k, rr in sorted(groups.items()):
        a,b=[r['baseline'] for r in rr],[r['candidate'] for r in rr]
        out[k]=dict(n=len(rr),changed=sum(r['changed'] for r in rr),
                    exact_before=sum(x['exact'] for x in a),exact_after=sum(x['exact'] for x in b),
                    words=sum(x['words'] for x in a),edits_before=sum(x['edits'] for x in a),
                    edits_after=sum(x['edits'] for x in b),en_edits_before=sum(x['en_edits'] for x in a),
                    en_edits_after=sum(x['en_edits'] for x in b),ru_edits_before=sum(x['ru_edits'] for x in a),
                    ru_edits_after=sum(x['ru_edits'] for x in b),
                    gained=sum(not x['exact'] and y['exact'] for x,y in zip(a,b)),
                    lost=sum(x['exact'] and not y['exact'] for x,y in zip(a,b)),
                    new_bad=sum(any(not x[f] and y[f] for f in ('false_accept','noise_output','correction','empty')) for x,y in zip(a,b)),
                    split_oracle_exact=sum(r['oracle_exact'] for r in rr),
                    p95_compute_ms=sorted(r['compute_ms'] for r in rr)[(95*len(rr)+99)//100-1])
    return out


def screen(groups):
    syn=groups.get('synthetic_mixed',{}); human=groups.get('human_mixed',{})
    # Предварительный фильтр, не допуск в production.
    no_losses=all(g['lost']==0 and g['new_bad']==0 and g['edits_after']<=g['edits_before']
                  and g['ru_edits_after']<=g['ru_edits_before'] and g['en_edits_after']<=g['en_edits_before']
                  for g in groups.values())
    no_control_changes=all(not g['changed'] for k,g in groups.items() if not k.endswith('_mixed'))
    return dict(synthetic_gain=syn.get('gained',0)-syn.get('lost',0),
                human_gain=human.get('gained',0)-human.get('lost',0),
                no_losses=no_losses,no_control_changes=no_control_changes,
                promising=bool(human and syn.get('gained',0)>=3 and human['gained']>=1 and
                               no_losses and no_control_changes))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--synthetic',type=Path,default=SYNTHETIC)
    p.add_argument('--prior',type=Path,default=DEFAULT_PRIOR)
    p.add_argument('--output',type=Path,default=OUT)
    p.add_argument('--prepare-only',action='store_true')
    a=p.parse_args();os.umask(0o077)
    output=resolve_report_path(a.output)
    if output in (a.synthetic.resolve(),a.prior.resolve()):
        p.error('Нельзя перезаписать прошлый отчёт')
    jobs,identity=prepare(a.synthetic,a.prior)
    print('Клипов:',len(jobs),dict((k,sum(j['group']==k for j in jobs)) for k in sorted({j['group'] for j in jobs})),flush=True)
    if a.prepare_only:return
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_IMPLICIT_TOKEN='1')
    from huggingface_hub import snapshot_download
    if versions(VERSIONS)!=VERSIONS:raise RuntimeError('Нужны прежние версии Qwen: '+str(VERSIONS))
    path=Path(snapshot_download(REPO,revision=REVISION,local_files_only=True))
    if path.name!=REVISION:raise RuntimeError('Не совпадает ревизия Qwen')
    identity.update(model=REPO,revision=REVISION,versions=VERSIONS)
    output.mkdir(parents=True,exist_ok=True)
    journal=output/'journal.LOCAL.json'
    state=get(journal) if journal.exists() else dict(identity=identity,rows={})
    if state['identity']!=identity or not set(state['rows'])<={j['id'] for j in jobs}:
        raise ValueError('Выбери новый --output: состав или код изменился')
    rows=state['rows']
    def save():
        atomic(journal,state)
        public=[r['metrics'] for r in rows.values()]
        atomic(output/'share.json',dict(protocol='codeswitch-segments-v1',complete=len(rows)==len(jobs),
               count=len(rows),total=len(jobs),identity=identity,summary=summary(public),records=public,
               exploratory_screen=screen(summary(public)) if len(rows)==len(jobs) else None,
               limits=['Сценарии TTS и proxy не являются дословной человеческой речью.',
                       'Границы выбираются по всей записи, compute_ms не является задержкой стриминга.',
                       'Oracle — только верхняя граница, не способ выбора транскрипции.']))
    save()
    if len(rows)<len(jobs):
        print('Загрузка одного Qwen.',flush=True);decode=decode_model(path)
        for j in jobs:
            if j['id'] in rows:continue
            result=replay(j['pcm'],decode)
            b,c=[measure(j,result[k]) for k in ('baseline','candidate')]
            if not check_baseline(j,result):
                raise RuntimeError('Не совпал прежний baseline: '+j['id'])
            m=dict(id=j['id'],group=j['group'],baseline=b,candidate=c,changed=result['changed'],
                   calls=result['calls'],compute_ms=result['compute_ms'],partitions=len(result['trials']),
                   oracle_exact=b['exact'] or any(tokens(j['reference']) and same_words(j['reference'],v['output']) for v in result['trials']))
            rows[j['id']]=dict(metrics=m,reference=j['reference'],result=result)
            save();print(f"Qwen: {len(rows)}/{len(jobs)} | {j['group']}",flush=True)
    print('Для передачи:',output/'share.json',flush=True)


if __name__=='__main__':main()
