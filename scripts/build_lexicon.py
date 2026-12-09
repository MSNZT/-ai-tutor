import argparse
import json
from pathlib import Path
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.dictionary import Dictionary
from ai_tutor.tutor.lexicon import LearningLexicon, build_lexicon

ROOT = Path(__file__).resolve().parents[1]

def main():
    p = argparse.ArgumentParser(description='Build/query offline learning lexicon')
    p.add_argument('--db', type=Path, default=ROOT/'data/learning_lexicon.db')
    commands = p.add_subparsers(dest='command',required=True)
    b = commands.add_parser('build')
    b.add_argument('--en',type=Path); b.add_argument('--es',type=Path)
    b.add_argument('--seed-only',action='store_true')
    b.add_argument('--skip-invalid', action='store_true', help='Warn and skip invalid single-line corpus records; default is strict')
    commands.add_parser('stats')
    q = commands.add_parser('lookup'); q.add_argument('language',choices=('en','es')); q.add_argument('text')
    q.add_argument('--reference', action='store_true')
    q = commands.add_parser('block'); q.add_argument('id')
    q = commands.add_parser('level'); q.add_argument('language',choices=('en','es')); q.add_argument('level'); q.add_argument('--kind'); q.add_argument('--limit',type=int,default=20)
    args = p.parse_args(); lex = LearningLexicon(args.db)
    if args.command=='build':
        if args.seed_only and (args.en or args.es): p.error('--seed-only cannot be combined with corpora')
        if not args.seed_only and not (args.en and args.es): p.error('provide both --en and --es, or explicitly --seed-only')
        c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        result=build_lexicon(args.db,c,ROOT/'resources/lexicon/curated.jsonl', {k:v for k,v in [('en',args.en),('es',args.es)] if v}, skip_invalid=args.skip_invalid)
    elif args.command=='stats': result=lex.stats()
    elif args.command=='lookup':
        result=lex.lookup(args.text,args.language)
        if args.reference: result=[lex.reference(x['id'],Dictionary(ROOT/'data/dictionary.db')) for x in result]
    elif args.command=='block': result=lex.for_block(args.id)
    else: result=lex.candidates(args.language,args.level,args.kind,args.limit)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
