"""Objective-based, authored English text course. No model owns course transitions.

Only independent evidence from the current bank version counts. Practice checks
recognition; check requires two distinct production scenarios for every goal.
These are immediate text-learning checks, not durable mastery or CEFR placement.
"""
import json
from pathlib import Path
from copy import deepcopy
import random
from .curriculum import AUTHORED_LEVELS

BANK = Path(__file__).resolve().parents[3] / 'resources/pedagogy/en_a0_v1.json'


class Pedagogy:
    def __init__(self, lesson, validate, path=BANK):
        self.lesson = lesson
        self.conn, self.pid = lesson.conn, lesson.profile_id
        self.version = 1
        self.blocks = {}
        for level in AUTHORED_LEVELS if lesson.language == 'en' else ():
            bank = path if level == 'A0' else path.with_name(f'en_{level.lower()}_v1.json')
            data = json.loads(bank.read_text(encoding='utf-8'))
            if data['version'] != self.version or data['language'] != 'en':
                raise ValueError(f'Unsupported pedagogy bank: {bank}')
            expected = {b.id for b in lesson.curriculum.blocks('en',level)
                        if b.kind not in ('listening','pronunciation')}
            if set(data['blocks']) != expected:
                raise ValueError(f'Incomplete authored {level} text course')
            self.blocks.update(data['blocks'])
        ids = set()
        for block, goals in self.blocks.items():
            if lesson.curriculum.get(block).level not in AUTHORED_LEVELS or lesson.curriculum.get(block).kind in ('listening','pronunciation') or not goals:
                raise ValueError('Invalid authored block')
            goal_ids = set()
            for goal in goals:
                if goal['id'] in goal_ids or not goal['title'].strip() or not goal['explanation'].strip():
                    raise ValueError('Invalid authored objective')
                goal_ids.add(goal['id'])
                for task in goal['tasks']:
                    if (block, task['id']) in ids or task['phase'] not in ('practice','check'):
                        raise ValueError('Invalid authored task')
                    ids.add((block,task['id']))
                    task['exercise'] = validate(task['exercise'])
                    if (task['phase']=='practice' and task['exercise']['kind']!='choice') or (task['phase']=='check' and task['exercise']['kind']!='free_response'):
                        raise ValueError('Unexpected task kind for authored phase')
                    if not task['feedback'].strip(): raise ValueError('Missing feedback')
                if sum(t['phase']=='practice' for t in goal['tasks']) < 2 or sum(t['phase']=='check' for t in goal['tasks']) < 2:
                    raise ValueError('Incomplete objective evidence')

    def supports(self, block_id):
        return block_id in self.blocks

    def _records(self, block_id, phase):
        records = []
        for row in self.conn.execute('''select * from exercises where profile_id=? and block_id=? and phase=?
                and state in ('answered','cancelled') order by id''',(self.pid,block_id,phase)):
            ex = json.loads(row['payload'])
            meta = ex.get('pedagogy', {})
            if not ex.get('practice_only') and meta.get('version') == self.version:
                records.append((row, meta))
        return records

    def status(self, block_id, phase):
        if phase=='intro': phase='practice'
        if not self.supports(block_id) or phase not in ('practice','check'):
            raise ValueError('No authored plan for this phase')
        records = self._records(block_id,phase)
        objectives=[]
        for goal in self.blocks[block_id]:
            tasks={t['id'] for t in goal['tasks'] if t['phase']==phase}
            successes=set()
            for row,meta in records:
                if meta.get('goal')!=goal['id'] or meta.get('task') not in tasks:continue
                if row['state']=='answered' and not row['hint_used'] and json.loads(row['grade'])['result']=='correct':
                    successes.add(meta['task'])
                else:
                    # A failed or assisted attempt reopens only this objective.
                    successes.clear()
            required=1 if phase=='practice' else 2
            objectives.append({'id':goal['id'],'title':goal['title'],'passed_tasks':sorted(successes),
                               'required':required,'ready':len(successes)>=required})
        return {'phase':phase,'objectives':objectives,'ready':all(o['ready'] for o in objectives)}

    def next_task(self, block_id, phase, kind=None):
        status = self.status(block_id,phase)
        missing = [o for o in status['objectives'] if not o['ready']]
        if not missing:
            raise ValueError('All authored objectives already checked; finish this phase')
        goal = next(g for g in self.blocks[block_id] if g['id']==missing[0]['id'])
        records = self._records(block_id,status['phase'])
        recent = {meta.get('task'):row['id'] for row,meta in records}
        eligible = [t for t in goal['tasks'] if t['phase']==status['phase'] and t['id'] not in missing[0]['passed_tasks']]
        if kind is not None:
            eligible = [t for t in eligible if t['exercise']['kind']==kind]
        if not eligible:
            raise ValueError('Для этого этапа используй автоматический выбор задания по уроку.')
        task = min(eligible,key=lambda t:recent.get(t['id'],-1))
        ex = deepcopy(task['exercise'])
        if ex['options']: random.shuffle(ex['options'])
        ex['pedagogy']={'version':self.version,'goal':goal['id'],'task':task['id'],'feedback':task['feedback']}
        if goal.get('lexical_focus'):ex['pedagogy']['lexical_focus']=True
        return ex

    def explanation(self, block_id, phase):
        """Display authored material on explicit course requests, not on unrelated chat."""
        block=self.lesson.curriculum.get(block_id)
        goals=self.blocks[block_id]
        if phase=='intro':
            lines=[f'Начнём урок «{block.title}».', *(g['explanation'] for g in goals if not g.get('lexical_focus'))]
            lines.append('Сначала проверим понимание, затем попробуем ответить самостоятельно. Готов к первому заданию по уроку?')
        else:
            status=self.status(block_id,phase)
            goal=next((g for g,o in zip(goals,status['objectives']) if not o['ready']),None)
            if goal is None:return 'Все цели этого этапа проверены. Можно продолжать.'
            lines=[f'Сейчас отрабатываем: {goal["title"].lower()}.', goal['explanation'],
                   'Попробуй вспомнить выражение самостоятельно, когда будешь готов к следующему заданию.']
        return '\n\n'.join(lines)

    def context(self, block_id, phase):
        goals = self.blocks[block_id]
        status = self.status(block_id,phase)
        # Do not add the pilot's solution material to the check context. Pending
        # exercises are isolated by the surrounding context engine.
        text = ['Учебные цели текущего урока. Объясняй последовательно; не утверждай, что материал выучен надолго.']
        for goal, obj in zip(goals,status['objectives']):
            text.append(f"{goal['title']}: {'проверено' if obj['ready'] else 'ещё проверяется'}")
            if phase!='check': text.append(goal['explanation'])
        return '\n'.join(text)
