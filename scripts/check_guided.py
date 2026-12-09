"""Local MLX smoke test; no profile/database changes."""
import json
import os
from time import perf_counter
from ai_tutor.config import Config
from ai_tutor.inference.llm import LLM
from ai_tutor.inference.guided import exercise_schema, grade_schema
from ai_tutor.tutor.exercise import KINDS, RESULTS, GRADE_PROMPT, validate_exercise


def main():
    os.environ['AI_TUTOR_GUIDED']='1'
    os.environ.setdefault('HF_HUB_OFFLINE','1')
    model=LLM(Config())
    choice=exercise_schema('choice',KINDS)
    t=perf_counter()
    raw=model.extract_structured('Return ONLY a JSON object with prompt, options, correct_index (zero-based), hint, criterion. Options is an array of strings. Use one objectively correct answer.', 'Create a Russian multiple choice question for the meaning of hello; use 3 options.',choice)
    d=json.loads(raw)
    assert type(d['correct_index']) is int and 0<=d['correct_index']<len(d['options'])
    validate_exercise(dict(kind='choice',prompt=d['prompt'],items=[],options=d['options'],answers=[d['options'][d['correct_index']]],hint=d['hint'],criterion=d['criterion']),'choice')
    print('Choice OK:',round(perf_counter()-t,3),'s',json.dumps(d,ensure_ascii=False))
    assert d['options'][d['correct_index']].strip().casefold() == 'привет', 'Wrong hello translation'
    cases = [
        ('Greet a friend in English.', 'Use an appropriate casual greeting.', ['Hello!', 'Hey!'], 'Hi!', 'correct'),
        ('Greet a friend and ask how they are in English.', 'Include a greeting and a question about how the friend is.', ['Hi! How are you?'], 'Hi!', 'partial'),
        ('Greet a friend in English.', 'Use an appropriate casual greeting.', ['Hello!', 'Hey!'], 'Goodbye!', 'incorrect'),
    ]
    failures = []
    for prompt, criterion, answers, answer, expected in cases:
        exercise=validate_exercise(dict(kind='free_response',prompt=prompt,items=[],options=[],answers=answers,hint='Think about a greeting.',criterion=criterion))
        payload=json.dumps({'language':'en','exercise':exercise,'answer':answer},ensure_ascii=False)
        t=perf_counter()
        raw=model.extract_structured(GRADE_PROMPT,payload,grade_schema(RESULTS))
        d=json.loads(raw)
        assert set(d)=={'result','feedback','evidence'} and d['result'] in RESULTS and d['evidence'] and d['evidence'] in answer
        ok=d['result']==expected
        print('Grade semantic '+('OK' if ok else 'FAIL')+':',round(perf_counter()-t,3),'s', 'expected='+expected,json.dumps(d,ensure_ascii=False))
        if not ok: failures.append((prompt,answer,expected,d['result']))
    if failures: raise AssertionError(f'Pedagogical grading mismatches: {failures}')

if __name__=='__main__': main()
