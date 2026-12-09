"""Read-only A0–C1 course map; no model or database dependency."""
from dataclasses import dataclass
import json
from pathlib import Path

LEVELS = ('A0', 'A1', 'A2', 'B1', 'B2', 'C1')
# English levels with authored text banks; audio remains separately deferred.
AUTHORED_LEVELS = LEVELS
KINDS = ('grammar', 'integration', 'communication', 'pronunciation', 'listening',
         'reading', 'writing', 'mediation', 'review')


@dataclass(frozen=True)
class Block:
    id: str
    level: str
    title: str
    goal: str
    prerequisites: tuple[str, ...]
    grammar: str
    knowledge_ids: tuple[str, ...]
    examples: tuple[str, ...]
    usage: str
    skills: tuple[str, ...]
    kind: str
    lexical_targets: tuple[str, ...]
    practice: str

    def prompt_context(self) -> str:
        """Only the selected block; never the full curriculum or lexicon."""
        parts = [f'Learning block {self.id} ({self.level}, {self.kind}): {self.title}',
                 f'Goal: {self.goal}']
        if self.grammar:
            parts.append(f'Grammar: {self.grammar}')
        parts.append(f'Examples: {" | ".join(self.examples)}')
        if self.usage:
            parts.append(f'Usage: {self.usage}')
        if self.lexical_targets:
            parts.append(f'Lexical targets: {" | ".join(self.lexical_targets)}')
        parts.extend((f'Practice: {self.practice}', f'Skills to practice: {" | ".join(self.skills)}'))
        return '\n'.join(parts)


class Curriculum:
    def __init__(self, path: Path, knowledge_path: Path):
        self._blocks: dict[str, tuple[Block, ...]] = {}
        self._index: dict[str, Block] = {}
        for lang in ('en', 'es'):
            data = json.loads((path / f'{lang}.json').read_text(encoding='utf-8'))
            if data['schema_version'] != 2 or data['language'] != lang:
                raise ValueError(f'Unsupported curriculum: {lang}')
            known = {x['id'] for x in json.loads((knowledge_path / f'{lang}.json').read_text(encoding='utf-8'))}
            seen = set()
            blocks = []
            for raw in data['blocks']:
                for key in ('id', 'level', 'title', 'goal', 'kind', 'practice'):
                    if not isinstance(raw[key], str) or not raw[key].strip():
                        raise ValueError(f'Invalid {key} in {lang} curriculum')
                for key in ('grammar', 'usage'):
                    if not isinstance(raw[key], str):
                        raise ValueError(f'Invalid {key} in {raw["id"]}')
                for key in ('prerequisites', 'knowledge_ids', 'examples', 'skills', 'lexical_targets'):
                    if not isinstance(raw[key], list) or any(not isinstance(x, str) or not x.strip() for x in raw[key]):
                        raise ValueError(f'Invalid {key} in {raw["id"]}')
                    if key in ('examples', 'skills') and not raw[key]:
                        raise ValueError(f'Empty {key} in {raw["id"]}')
                    if len(raw[key]) != len(set(raw[key])):
                        raise ValueError(f'Duplicate {key} in {raw["id"]}')
                block = Block(**{k: tuple(v) if isinstance(v, list) else v for k, v in raw.items()})
                if not block.id.startswith(f'{lang}.') or block.id in seen:
                    raise ValueError(f'Invalid or duplicate block ID: {block.id}')
                if block.level not in LEVELS or (blocks and LEVELS.index(blocks[-1].level) > LEVELS.index(block.level)):
                    raise ValueError(f'Invalid level order: {block.id}')
                if block.kind not in KINDS or (block.kind == 'grammar' and not block.grammar.strip()):
                    raise ValueError(f'Invalid kind or grammar: {block.id}')
                if not set(block.prerequisites) <= seen:
                    raise ValueError(f'Invalid prerequisite: {block.id}')
                if not set(block.knowledge_ids) <= known:
                    raise ValueError(f'Unknown grammar card: {block.id}')
                seen.add(block.id)
                blocks.append(block)
            if {b.level for b in blocks} != set(LEVELS):
                raise ValueError(f'Missing curriculum level: {lang}')
            self._blocks[lang] = tuple(blocks)
            self._index.update((b.id, b) for b in blocks)

    def blocks(self, language: str, level: str | None = None, kind: str | None = None) -> tuple[Block, ...]:
        if language not in self._blocks:
            raise ValueError(f'Unsupported language: {language}')
        if level is not None and level not in LEVELS:
            raise ValueError(f'Unsupported curriculum level: {level}')
        if kind is not None and kind not in KINDS:
            raise ValueError(f'Unsupported block kind: {kind}')
        return tuple(b for b in self._blocks[language] if (level is None or b.level == level)
                     and (kind is None or b.kind == kind))

    def get(self, block_id: str) -> Block:
        return self._index[block_id]

    def next_block(self, language: str, completed: set[str], level: str | None = None) -> Block | None:
        """Pure selection only; a later lesson engine owns verified completion."""
        return next((b for b in self.blocks(language, level)
                     if b.id not in completed and set(b.prerequisites) <= completed), None)
