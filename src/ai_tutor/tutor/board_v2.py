"""Bounded visual teaching aids for V2, never independent assessment."""
import json
from uuid import uuid4
from .board import decode, _pairs
from .board_practice_v2 import KINDS,validate

TYPES=('show_text','show_grammar','show_examples','show_vocabulary',
       'show_table','show_comparison','show_flashcard','show_correction')
MAX_WIRE=1800
# A single optional string avoids unions and conditional schema constructs
# unsupported by the existing guided decoders. Contents are validated locally.
FIELD={'type':'string','maxLength':MAX_WIRE}
PROMPT="""
Optional teaching_card: only for an explanation/help request in ordinary
practice, return ONE compact JSON-encoded string, not an object. It is
displayed alongside your spoken reply. Omit for answers, praise, controls,
repeats and tests. Use only material relevant to your actual explanation.
Examples of the inner object:
{"type":"show_grammar","payload":{"title":"Present Simple","rule":"I work / she works","examples":["I work here.","She works here."]}}
{"type":"show_table","payload":{"title":"Forms","headers":["Subject","Verb"],"rows":[["I","work"],["She","works"]]}}
{"type":"show_vocabulary","payload":{"title":"Words","entries":[["hello","привет"]]}}
{"type":"show_comparison","payload":{"title":"Register","entries":[["Hi","Informal"],["Hello","Neutral"]]}}
{"type":"show_examples","payload":{"title":"Examples","examples":["I work here."]}}
{"type":"show_text","payload":{"title":"Note","text":"Use a subject."}}
{"type":"show_flashcard","payload":{"front":"Thank you","back":"Спасибо"}}
{"type":"show_correction","payload":{"original":"She work","corrected":"She works","explanation":"Third person singular"}}
For a useful short screen exercise during help, optionally choose one of:
{"type":"practice_choice","payload":{"prompt":"Choose the correct sentence.","options":["She works.","She work."],"answer":0,"explanation":"Third person singular takes -s."}}
{"type":"practice_reorder","payload":{"prompt":"Build a sentence.","words":["I","work","here."],"explanation":"Subject, verb, place."}}
For choice, answer is the zero-based index of exactly one correct option.
For reorder, words must be in the correct order; the app shuffles them.
Do not say the answer in the spoken reply for an exercise. The learner can skip.
Keep it short, no IDs, no commands, no URLs, no executable code, no course score. Use Russian scaffolding when appropriate. The app handles
display. Never speak the JSON or require a card for every response.
"""

def _safe(value):
    if isinstance(value,str):
        return not any(x in value.casefold() for x in ('http://','https://','<','>','```','javascript:','file:'))
    if isinstance(value,list):
        return all(_safe(x) for x in value)
    if isinstance(value,dict):
        return all(_safe(x) for x in value.values())
    return False

def parse_card(raw):
    if not isinstance(raw,str) or not 0<len(raw)<=MAX_WIRE:
        return None
    try:
        obj=json.loads(raw,object_pairs_hook=_pairs)
        if isinstance(obj,dict) and obj.get('type') in KINDS:
            if set(obj)!={'type','payload'}:
                return None
            p=validate(obj['type'],obj['payload'])
            if not _safe({k:v for k,v in p.items() if k!='answer'}):
                return None
            return {'type':obj['type'],'payload':p,'id':uuid4().hex}
        card=decode(raw)
        if set(card)!={'type','payload'} or card['type'] not in TYPES or not _safe(card['payload']):
            return None
        return {'type':card['type'],'payload':card['payload'],'id':uuid4().hex}
    except (ValueError,TypeError,KeyError,RecursionError):
        return None

def restore_card(raw):
    if not isinstance(raw,dict) or set(raw)!={'type','payload','id'}:
        return None
    try:
        # Validate saved cards too, and use a fresh UI identity on restore.
        return parse_card(json.dumps({'type':raw['type'],'payload':raw['payload']},ensure_ascii=False))
    except (ValueError,TypeError,RecursionError):
        return None

def attach_card(result,card,*,task,session):
    # No visual aid in an independent attempt, checkpoint, lexical recall,
    # or connected roleplay. The existing assistance ledger is authoritative.
    if (card and session.task is task and not session.checkpoint and
        not session.marathon and not session.conversation and not task.review and
        result.get('intent') in ('question','uncertain','simpler','explain_again','more_detail') and
        session.support not in ('none','replay')):
        result['teaching_card']=card
    return result
