import argparse
from pathlib import Path
from ai_tutor.tutor.curriculum import Curriculum, LEVELS

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description='Validate the local A0–C1 course map.')
    parser.add_argument('--list', action='store_true', help='Print every block')
    args = parser.parse_args()
    curriculum = Curriculum(ROOT / 'resources/curriculum', ROOT / 'resources/knowledge')
    for lang in ('en', 'es'):
        blocks = curriculum.blocks(lang)
        print(f'{lang}: {len(blocks)} blocks')
        for level in LEVELS:
            subset = curriculum.blocks(lang, level)
            grammar = [b for b in subset if b.kind == 'grammar']
            linked = sum(bool(b.knowledge_ids) for b in grammar)
            lexical = sum(len(b.lexical_targets) for b in subset)
            print(f'  {level}: {len(subset)} blocks | grammar {len(grammar)} | grammar with RAG links {linked}/{len(grammar)} | lexical targets {lexical}')
        completed = set()
        for block in blocks:
            if curriculum.next_block(lang, completed) != block:
                raise RuntimeError(f'Unreachable block: {block.id}')
            if args.list:
                print(f'  {block.level} {block.id}: {block.title}')
            completed.add(block.id)
        if curriculum.next_block(lang, completed) is not None:
            raise RuntimeError(f'Unexpected remaining block: {lang}')
    print('Curriculum check passed.')


if __name__ == '__main__':
    main()
