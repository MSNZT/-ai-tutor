"""Listening word-order support. No LLM, persistence or progression decisions."""
import re
from random import SystemRandom
from uuid import uuid4

WORD=re.compile(r"[A-Za-z]+(?:[’'-][A-Za-z]+)*")


class ListeningTiles:
    def __init__(self,task_id,utterance):
        words=WORD.findall(utterance)
        if not 3<=len(words)<=12 or len({w.casefold() for w in words})<2:
            raise ValueError('Для этой короткой реплики сборка слов не подходит.')
        self.task_id=task_id
        self.id=uuid4().hex
        self._answer=[w.casefold().replace('’',"'") for w in words]
        items=[{'id':uuid4().hex,'word':w} for w in words]
        SystemRandom().shuffle(items)
        # Don't start with the correct visible ordering, even by chance.
        if [x['word'].casefold().replace('’',"'") for x in items]==self._answer:
            i=next(i for i,x in enumerate(items[1:],1)
                   if x['word'].casefold().replace('’',"'")!=self._answer[0])
            items[0],items[i]=items[i],items[0]
        self.items=items
        self.attempts=0
        self.solved=False

    def public(self):
        return {'id':self.id,'task_id':self.task_id,'items':[dict(x) for x in self.items],
                'attempts':self.attempts,'solved':self.solved}

    def submit(self,ids):
        if self.solved:
            raise ValueError('Сборка уже завершена.')
        lookup={x['id']:x['word'] for x in self.items}
        if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or len(ids)!=len(lookup) or set(ids)!=set(lookup):
            raise ValueError('Используй каждую плитку ровно один раз.')
        self.attempts+=1
        self.solved=[lookup[i].casefold().replace('’',"'") for i in ids]==self._answer
        return self.solved
