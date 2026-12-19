"""Small unscored practice inside an explicitly assisted lesson turn."""
import re
from random import Random
from .board import _string
from .dictionary import key

KINDS=('practice_choice','practice_reorder')

def validate(typ,p):
    def short(s,n=180):
        s=_string(s)
        if len(s)>n or '\n' in s or '\t' in s:
            raise ValueError('Long exercise field')
        return s
    def items(v,low,high):
        if not isinstance(v,list) or not low<=len(v)<=high:
            raise ValueError('Invalid exercise options')
        return [short(x,80) for x in v]
    if not isinstance(p,dict):
        raise ValueError('Invalid exercise')
    if typ=='practice_choice':
        if set(p)!={'prompt','options','answer','explanation'}:
            raise ValueError('Invalid choice fields')
        opts=items(p['options'],2,5)
        if len({key(x) for x in opts})!=len(opts) or type(p['answer']) is not int or not 0<=p['answer']<len(opts):
            raise ValueError('Invalid choice answer')
    elif typ=='practice_reorder':
        if set(p)!={'prompt','words','explanation'}:
            raise ValueError('Invalid reorder fields')
        words=items(p['words'],3,10)
        if any(not re.fullmatch(r"[A-Za-z]+(?:['’-][A-Za-z]+)*[.!?]?",x) for x in words) or len({key(x) for x in words})<2:
            raise ValueError('Invalid word tiles')
    else:
        raise ValueError('Unknown exercise')
    short(p['prompt'],250)
    short(p['explanation'],400)
    return p

def public(card,result=None):
    p=card['payload']; typ=card['type']
    labels=p['options'] if typ=='practice_choice' else p['words']
    indices=list(range(len(labels)))
    Random(card['id']).shuffle(indices)
    if typ=='practice_reorder' and [key(labels[i]) for i in indices]==[key(w) for w in labels]:
        first=next(i for i in range(1,len(indices)) if key(labels[indices[i]])!=key(labels[indices[0]]))
        indices[0],indices[first]=indices[first],indices[0]
    return {'id':card['id'],'type':typ,'prompt':p['prompt'],
            'items':[{'id':i,'text':labels[j]} for i,j in enumerate(indices)],
            'result':result}

def grade(card,ids):
    view=public(card)
    items=view['items'];p=card['payload']
    count=1 if card['type']=='practice_choice' else len(items)
    if not isinstance(ids,list) or len(ids)!=count or any(type(i) is not int or not 0<=i<len(items) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('Выбери все необходимые варианты.')
    chosen=[items[i]['text'] for i in ids]
    expected=[p['options'][p['answer']]] if card['type']=='practice_choice' else p['words']
    return {'correct':[key(x) for x in chosen]==[key(x) for x in expected],
            'answer':' '.join(expected),'explanation':p['explanation']}
