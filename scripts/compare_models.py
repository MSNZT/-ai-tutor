"""Run the frozen English comparison suite in independent, offline processes."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / 'benchmarks/model_comparison_cases.json'
DEFAULT_MODELS = ('qwen35-9b', 'qwen35-9b-q6', 'gemma-12b-q4', 'ministral-8b', 'ministral-14b', 'mimo-9b')
MEMORY_BUDGET_BYTES = 10_000_000_000
SETTINGS = ('fingerprint', 'suite_version', 'suite', 'seed', 'context_tokens', 'max_tokens',
            'guided', 'orchestrator', 'pedagogy', 'prefix_cache_disabled', 'language_filter',
            'platform', 'packages', 'resources', 'prompt_profile')


def atomic_json(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def summarize(report):
    results = report['results']
    chat = [t for r in results for t in r.get('turns', []) if t['input'].get('action', 'chat') == 'chat']
    grade = [r for r in results if r['kind'] == 'grade']
    first = [t['metrics']['first_text_s'] for t in chat if t.get('metrics', {}).get('first_text_s') is not None]
    peak = max([report.get('mlx_peak_bytes_load') or 0, *[r.get('mlx_peak_bytes_case') or 0 for r in results]])
    return {
        'automatic': report.get('summary'),
        'grading_correct': sum(any(c['name'] == 'expected_grade' and c['pass'] for c in r['checks']) for r in grade),
        'grading_total': len(grade),
        'chat_turns': len(chat),
        'median_chat_wall_s': round(statistics.median(t['wall_s'] for t in chat), 3) if chat else None,
        'median_first_text_s': round(statistics.median(first), 3) if first else None,
        'peak_mlx_bytes': peak or None,
        'within_mlx_budget': peak <= MEMORY_BUDGET_BYTES if peak else None,
        'peak_process_rss_bytes': report.get('peak_process_rss_bytes'),
        'semantic_review': 'pending',
    }


def validate_report(report, expected_ids, model, seed, prompt_profile=None):
    problems = []
    if report.get('complete') is not True: problems.append('incomplete evaluation')
    if report.get('model') != model: problems.append('wrong model')
    if report.get('seed') != seed: problems.append('wrong seed')
    if prompt_profile is not None and report.get('prompt_profile') != prompt_profile: problems.append('wrong prompt profile')
    for key, value in {'suite':'model-comparison','language_filter':'en','orchestrator':True,'pedagogy':True,'guided':True}.items():
        if report.get(key) != value: problems.append('unexpected ' + key)
    if [r.get('id') for r in report.get('results', [])] != expected_ids: problems.append('case list differs')
    return problems


def comparability(runs):
    good = [r for r in runs if r['status'] == 'complete']
    if len(good) < 2: return {'comparable':False,'reason':'Fewer than two complete evaluations'}
    reference = good[0]['report']
    differences = sorted({key for run in good[1:] for key in SETTINGS if run['report'].get(key) != reference.get(key)})
    return {'comparable':not differences,'different_settings':differences,'models':[r['model'] for r in good]}


def main():
    from ai_tutor.config import MODELS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', nargs='+', choices=MODELS, default=list(DEFAULT_MODELS))
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--prompt-profile', choices=('v1','compact-v2'), default='compact-v2')
    parser.add_argument('--download', action='store_true', help='Fetch missing model files from Hugging Face before offline inference')
    parser.add_argument('--output', type=Path, default=ROOT/'reports/model-comparison-expanded.json')
    args = parser.parse_args()
    if len(set(args.models)) != len(args.models): parser.error('Duplicate model')
    output = args.output.resolve()
    folder = output.parent / (output.stem + '-runs')
    if output.exists() or folder.exists(): parser.error('Output or run folder already exists; choose a different --output')
    suite = json.loads(SUITE.read_text(encoding='utf-8'))
    ids = [r['id'] for r in suite['cases']+suite['grades']]
    folder.mkdir(parents=True)
    bundle = {'version':2,'seed':args.seed,'prompt_profile':args.prompt_profile,'mlx_budget_bytes':MEMORY_BUDGET_BYTES,'expected_cases':ids,'requested_models':args.models,'runs':[],'complete':False}
    atomic_json(output,bundle)
    env = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    # Freeze caching setting for all candidates. Do not retain two MLX models in memory.
    env.pop('AI_TUTOR_DISABLE_PREFIX_CACHE', None)
    for model in args.models:
        print(f'\n=== {model} ===', flush=True)
        path = folder / f'{model}.json'
        cmd = [sys.executable, str(ROOT/'scripts/evaluate_tutor.py'), '--suite','model-comparison', '--language','en', '--orchestrator','--pedagogy','--model',model,'--seed',str(args.seed),'--prompt-profile',args.prompt_profile,'--output',str(path)]
        log = folder / f'{model}.stderr.log'
        download_status = None
        download_wall = None
        if args.download:
            print("Checking/downloading model weights (see download log)", flush=True)
            download_start = perf_counter()
            # Network access is confined to this separate weights-only subprocess.
            # No conversations or user data are passed to it.
            download_env = dict(os.environ)
            download_env.pop('HF_HUB_OFFLINE', None)
            download_env.pop('TRANSFORMERS_OFFLINE', None)
            with (folder / f'{model}.download.log').open('w', encoding='utf-8') as download_log:
                download = subprocess.run([sys.executable, str(ROOT/'scripts/download_eval_model.py'), MODELS[model]],
                                          cwd=ROOT, env=download_env, stdout=download_log, stderr=subprocess.STDOUT, check=False)
            download_status = download.returncode
            download_wall = round(perf_counter()-download_start,3)
            print("Download/cache check exit:", download_status, flush=True)
        start = perf_counter()
        with log.open('w', encoding='utf-8') as err:
            # Even if the network is down, try the offline cache; never fetch in inference.
            proc = subprocess.run(cmd, cwd=ROOT, env=env, stderr=err, check=False)
        run = {'model':model,'model_id':MODELS[model],'exit_code':proc.returncode,'process_wall_s':round(perf_counter()-start,3)}
        run['download_exit_code'] = download_status
        run['download_wall_s'] = download_wall
        if download_status not in (0, None):
            run['download_error_tail'] = (folder / f'{model}.download.log').read_text(encoding='utf-8',errors='replace')[-3000:]
        report = None
        if path.is_file():
            try: report = json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError) as exc: run['report_error'] = str(exc)
        if report is not None:
            run['report'] = report
            issues = validate_report(report, ids, model, args.seed, args.prompt_profile)
            if proc.returncode not in (0,1): issues.append('unexpected process exit code')
            run['issues'] = issues
            run['status'] = 'incomplete' if issues else 'complete'
            run['metrics'] = summarize(report)
        else:
            run['status'] = 'unavailable_or_failed'
        if run['status'] != 'complete':
            run['stderr_tail'] = log.read_text(encoding='utf-8',errors='replace')[-6000:]
        bundle['runs'].append(run)
        bundle['comparability'] = comparability(bundle['runs'])
        atomic_json(output,bundle)
        print(model,run['status'],flush=True)
    bundle['complete'] = all(r['status']=='complete' for r in bundle['runs'])
    atomic_json(output,bundle)
    print('\nReport:',output,flush=True)
    print(json.dumps(bundle['comparability'],ensure_ascii=False,indent=2))
    return 0 if bundle['complete'] and bundle['comparability']['comparable'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
