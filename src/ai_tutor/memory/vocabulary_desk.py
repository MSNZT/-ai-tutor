"""Independent vocabulary review: no tutor, model, microphone or course session."""
import csv
import io
from uuid import uuid4

from .repetition import Repetition
from .vocabulary import PersonalVocabulary


class VocabularyDesk:
    def __init__(self, storage, profile_id):
        self.storage = storage
        row = storage.conn.execute('select * from profiles where id=?', (profile_id,)).fetchone()
        if row is None:
            raise ValueError('Профиль не найден.')
        self.profile = dict(row)
        self.vocab = PersonalVocabulary(storage, profile_id)
        self.repetition = Repetition(storage.conn, profile_id)
        self.queue = []
        self.current = None
        self.revealed = False
        self.completed = 0
        self.total = 0
        self.status = 'idle'

    def start(self):
        if self.status == 'active':
            raise ValueError('Сначала завершите текущую тренировку.')
        self.queue = list(self.repetition.status(limit=20)['queue'])
        self.total = len(self.queue)
        self.completed = 0
        self.status = 'active'
        self._advance()

    def _advance(self):
        self.revealed = False
        self.current = None
        if not self.queue:
            self.status = 'finished'
            return
        scheduled = self.queue.pop(0)
        entry = self.vocab.get(scheduled['vocabulary_id'])
        if entry['archived']:
            self.total -= 1
            return self._advance()
        self.current = {'id': uuid4().hex, 'entry': entry, 'skill': scheduled['skill']}

    def _require_card(self, card_id):
        if self.status != 'active' or self.current is None or card_id != self.current['id']:
            raise ValueError('Карточка больше не актуальна.')
        return self.current

    def reveal(self, card_id):
        self._require_card(card_id)
        self.revealed = True

    def rate(self, card_id, remembered):
        card = self._require_card(card_id)
        if not self.revealed or type(remembered) is not bool:
            raise ValueError('Сначала откройте ответ и оцените себя.')
        self.vocab.observe(card['entry']['id'], card['skill'],
                           'correct' if remembered else 'incorrect',
                           'Standalone flashcard: self-rated recall', event_key='desk:' + card_id)
        self.completed += 1
        self._advance()

    def quick_rate(self,card_id):
        # Explicit self-rating without viewing the answer, not evidence of speech.
        self._require_card(card_id)
        self.reveal(card_id)
        self.rate(card_id,True)

    def stop(self):
        self.queue = []
        self.current = None
        self.revealed = False
        self.status = 'idle'

    def state(self):
        card = None
        if self.current is not None:
            c = self.current
            e = c['entry']
            recognition = c['skill'] == 'recognition'
            card = {'id': c['id'], 'skill': c['skill'],
                    'prompt': e['text'] if recognition else e['translation'],
                    'revealed': self.revealed}
            if self.revealed:
                card.update(answer=e['translation'] if recognition else e['text'],
                            example=e['example'])
        result = {'profile': self.profile, 'stats': self.vocab.stats(),
                  'due': self.repetition.status(limit=0)['due'],
                  'status': self.status, 'completed': self.completed, 'total': self.total,
                  'card': card}
        # Never send the dictionary (including answers) with an active flashcard.
        if self.status != 'active':
            result['entries'] = [{k: e[k] for k in ('id', 'text', 'translation', 'kind')}
                                 for e in self.vocab.list(limit=50)]
        return result

    def export_anki(self):
        if self.status == 'active':
            raise ValueError('Завершите тренировку перед экспортом.')
        output = io.StringIO(newline='')
        output.write('#separator:Tab\n#html:false\n')
        writer = csv.writer(output, delimiter='\t', lineterminator='\n', quoting=csv.QUOTE_ALL)
        rows = self.storage.conn.execute(
            """select text,sense,pos,translation,example from personal_vocabulary
               where profile_id=? and archived=0 and length(trim(translation))>0
                 and kind<>'personal_mistake' order by id""", (self.profile['id'],))
        for row in rows:
            text, sense, pos, translation, example = row
            qualifier = ', '.join(x for x in (pos, sense) if x)
            front = text + (' (' + qualifier + ')' if qualifier else '')
            back = translation + ('\n\n' + example if example else '')
            writer.writerow((front, back))
        return output.getvalue()
