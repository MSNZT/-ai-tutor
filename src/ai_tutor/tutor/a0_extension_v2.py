"""Load the authored A0 extension. No model or audio dependencies."""
import json
from pathlib import Path

PATH=Path(__file__).resolve().parents[3]/'resources/curriculum/v2/en_a0_extension.json'

def load(path=PATH):
    data=json.loads(path.read_text(encoding='utf-8'))
    if (data['version'],data['language'])!=(2,'en'):
        raise ValueError('Invalid A0 extension')
    ids={g['id'] for g in data['goals']}
    if len(ids)!=len(data['goals']) or ids!=set(data['material']):
        raise ValueError('A0 material/goal mismatch')
    for goal in ids:
        item=data['material'][goal]
        if not item['model'] or not item['board'] or any(len(item[k])!=3 for k in ('listening','speaking')):
            raise ValueError('Incomplete A0 material')
        if goal.rsplit('.',1)[-1] not in data['vocabulary']:
            raise ValueError('Missing vocabulary')
    return data

DATA=load()
