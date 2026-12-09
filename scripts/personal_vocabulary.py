"""Manage personal vocabulary without loading LLM/STT/TTS."""
import argparse
import json
from pathlib import Path
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary, PERSONAL_KINDS, SKILLS, RESULTS, STATES
from ai_tutor.tutor.lexicon import LearningLexicon
from ai_tutor.config import ROOT, LEVELS


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db', type=Path, default=ROOT/'data/tutor.db')
    p.add_argument('--lexicon', type=Path, default=ROOT/'data/learning_lexicon.db')
    p.add_argument('--profile', default='default')
    commands = p.add_subparsers(dest='command', required=True)
    a = commands.add_parser('add'); a.add_argument('text'); a.add_argument('--kind', choices=PERSONAL_KINDS, default='word')
    a.add_argument('--level', choices=LEVELS)
    for name in ('sense','pos','translation','example','register','region','notes'):
        a.add_argument('--'+name, default='')
    s = commands.add_parser('save'); s.add_argument('entry_id')
    q = commands.add_parser('list'); q.add_argument('--kind', choices=PERSONAL_KINDS); q.add_argument('--level', choices=LEVELS)
    q.add_argument('--state',choices=STATES); q.add_argument('--archived', action='store_true'); q.add_argument('--limit',type=int,default=50); q.add_argument('--offset',type=int,default=0)
    commands.add_parser('stats')
    for name in ('show','history','archive','restore','assess'):
        q = commands.add_parser(name); q.add_argument('id', type=int)
        if name == 'assess':
            q.add_argument('skill', choices=SKILLS); q.add_argument('result', choices=RESULTS); q.add_argument('--evidence', required=True)
            q.add_argument('--event-key')
    args = p.parse_args()
    storage = Storage(args.db)
    try:
        row = storage.conn.execute('select id from profiles where name=?',(args.profile,)).fetchone()
        if row is None:
            p.error('Unknown profile; create one in ai-tutor first or select an existing profile')
        v = PersonalVocabulary(storage,row[0])
        match args.command:
            case 'add': result = v.add(args.text, **{k:getattr(args,k) for k in ('kind','level','sense','pos','translation','example','register','region','notes')})
            case 'save': result = v.save(LearningLexicon(args.lexicon),args.entry_id)
            case 'list': result = v.list(kind=args.kind,level=args.level,state=args.state,archived=args.archived,limit=args.limit,offset=args.offset)
            case 'stats': result = v.stats()
            case 'show': result = v.get(args.id)
            case 'history': result = v.history(args.id)
            case 'archive' | 'restore': result = v.archive(args.id,args.command=='archive')
            case 'assess': result = v.observe(args.id,args.skill,args.result,args.evidence,event_key=args.event_key)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError, KeyError) as exc:
        p.error(str(exc))
    finally:
        storage.close()

if __name__ == '__main__': main()
