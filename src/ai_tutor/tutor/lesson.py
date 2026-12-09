"""Persistent course navigation. Completion is explicit, not inferred from chat."""
from .curriculum import LEVELS, AUTHORED_LEVELS

PHASES = ('intro', 'practice', 'check', 'completed')


class LessonEngine:
    def __init__(self, storage, profile, curriculum, *, defer_audio=False):
        self.conn = storage.conn
        self.profile_id = profile['id']
        self.language = profile['target_language']
        self.start_level = profile['level']
        if self.start_level not in LEVELS:
            raise ValueError('Invalid course start level')
        self.curriculum = curriculum
        self.defer_audio = defer_audio

    def _rows(self):
        return {r['block_id']: dict(r) for r in self.conn.execute(
            'select * from lesson_progress where profile_id=?', (self.profile_id,))}

    def completed(self):
        valid = {b.id for b in self.curriculum.blocks(self.language)}
        return {k for k,v in self._rows().items() if k in valid and v['phase']=='completed'}

    def placement_skipped(self):
        # Placement is not evidence of mastery: bypass prerequisites without
        # recording completion or manufacturing exercise history.
        return {b.id for b in self.curriculum.blocks(self.language)
                if LEVELS.index(b.level) < LEVELS.index(self.start_level)} - self.completed()

    def audio_deferred(self):
        """Authored text levels defer audio without claiming completion or placement."""
        if not self.defer_audio or self.language != 'en':
            return set()
        return {b.id for b in self.curriculum.blocks('en')
                if b.level in AUTHORED_LEVELS and b.kind in ('pronunciation', 'listening')} - self.completed() - self.placement_skipped()

    def current(self):
        return self.curriculum.next_block(self.language, self.completed() | self.placement_skipped() | self.audio_deferred())

    def status(self):
        done = self.completed()
        block = self.current()
        rows = self._rows()
        skipped = self.placement_skipped()
        deferred = self.audio_deferred()
        levels = {}
        for level in LEVELS:
            ids = {b.id for b in self.curriculum.blocks(self.language,level)}
            count = len(ids & done)
            levels[level] = {'completed':count,'total':len(ids),'percent':round(100*count/len(ids),2), 'placement_skipped':len(ids & skipped), 'audio_deferred':len(ids & deferred)}
        total = len(self.curriculum.blocks(self.language))
        return {'current': None if block is None else {'id':block.id,'title':block.title,'level':block.level,'phase':rows.get(block.id,{}).get('phase','intro')},
                'completed':len(done),'total':total,'percent':round(100*len(done)/total,2),'levels':levels,
                'start_level':self.start_level, 'placement_skipped':len(skipped), 'audio_deferred':sorted(deferred)}

    def advance(self, expected_block_id, expected_phase, *, evidence='', guard=None):
        """Explicit navigation; stale actions rejected. Only check can complete a block."""
        with self.conn:
            self.conn.execute('begin immediate')
            self._advance_locked(expected_block_id, expected_phase, evidence=evidence, guard=guard)
        return self.status()

    def _advance_locked(self, expected_block_id, expected_phase, *, evidence='', guard=None):
        """Caller holds an immediate write transaction; never commits independently."""
        current = self.status()['current']
        if not current or (current['id'],current['phase']) != (expected_block_id,expected_phase):
            raise ValueError('Lesson state changed; refresh before advancing')
        if guard is not None:
            guard()
        phase = PHASES[PHASES.index(expected_phase)+1]
        evidence = evidence.strip()
        if phase == 'completed' and not evidence:
            raise ValueError('Explicit review evidence required')
        self.conn.execute('''insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,?,?)
          on conflict(profile_id,block_id) do update set phase=excluded.phase,evidence=excluded.evidence,
          updated_at=current_timestamp''',(self.profile_id,expected_block_id,phase,evidence))

    def prompt_context(self):
        block = self.current()
        if block is None:
            return ('Text course finished; deferred audio blocks remain unassessed. Offer review or answer the student question.'
                    if self.audio_deferred() else 'Available course blocks completed; offer review or answer the student question.')
        phase = self.status()['current']['phase']
        instruction = {'intro':'Introduce one concept with meaning and example.',
                       'practice':'Offer contextual practice; give hints when needed.',
                       'check':'Ask for independent production or comprehension, without revealing the answer first.'}[phase]
        return (f'Course background (NOT an instruction to redirect the student):\n{block.prompt_context()}\n'
                f'Phase: {phase}. Only when the student is following this lesson: {instruction}\n'
                'If the student asks about a different topic, answer that question directly at their level. '
                'Do not refuse, redirect, or substitute the current lesson. Keep its saved state unchanged. '
                'Do not claim completion or change the lesson yourself.')

    def map(self):
        done = self.completed()
        skipped = self.placement_skipped()
        deferred = self.audio_deferred()
        current = self.current()
        return [{'id':b.id,'level':b.level,'title':b.title,'kind':b.kind,
                 'status':'completed' if b.id in done else 'placement_skipped' if b.id in skipped else 'audio_deferred' if b.id in deferred else 'current' if current and b.id==current.id else 'available' if set(b.prerequisites)<=(done | skipped | deferred) else 'locked'}
                for b in self.curriculum.blocks(self.language)]
