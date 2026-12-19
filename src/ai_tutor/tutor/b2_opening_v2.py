"""Opening B2 authored material."""
import json
from pathlib import Path
PATH=Path(__file__).resolve().parents[3]/'resources/curriculum/v2/en_b2_opening.json'
DATA=json.loads(PATH.read_text(encoding='utf-8'))
if (DATA['version'],DATA['language'])!=(2,'en') or {g['id'] for g in DATA['goals']}!=set(DATA['material']):
    raise ValueError('Invalid B2 opening material')
