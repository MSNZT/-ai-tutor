import csv
import io
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary


class VocabularyDeskTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.storage = Storage(Path(temp.name) / 'tutor.db')
        self.addCleanup(self.storage.close)
        self.en = self.storage.get_or_create_profile('English', 'en')['id']
        self.es = self.storage.get_or_create_profile('Spanish', 'es')['id']
        self.events = []
        def no_model(*args, **kwargs):
            self.fail('Offline vocabulary must not create a tutor')
        self.session = DesktopSession(self.storage, self.events.append, factory=no_model)
        self.word = PersonalVocabulary(self.storage, self.en).add('good morning', kind='expression', translation='доброе утро')
        PersonalVocabulary(self.storage, self.es).add('hola', translation='привет')

    def send(self, **request):
        return self.session.handle(request)

    def test_review_hides_answer_and_records_one_observation(self):
        self.send(action='open_vocabulary', profile_id=self.en)
        state = self.send(action='vocabulary_start')['offline_vocabulary']
        card = state['card']
        self.assertNotIn('answer', card)
        self.assertNotIn('entries', state)
        with self.assertRaises(ValueError):
            self.send(action='vocabulary_rate', card_id=card['id'], remembered=True)
        revealed = self.send(action='vocabulary_reveal', card_id=card['id'])['offline_vocabulary']['card']
        self.assertIn('answer', revealed)
        self.send(action='vocabulary_rate', card_id=card['id'], remembered=True)
        with self.assertRaises(ValueError):
            self.send(action='vocabulary_rate', card_id=card['id'], remembered=True)
        self.assertEqual(len(PersonalVocabulary(self.storage, self.en).history(self.word['id'])), 1)
        self.assertEqual(self.send(action='close_profile')['profiles'][0]['name'], 'English')
        self.assertIsNone(self.session.tutor)

    def test_export_and_delete_are_profile_scoped(self):
        self.send(action='open_vocabulary', profile_id=self.en)
        self.send(action='vocabulary_export')
        rows = list(csv.reader(io.StringIO('\n'.join(self.events[-1]['text'].splitlines()[2:])), delimiter='\t'))
        self.assertEqual(rows, [['good morning', 'доброе утро']])
        with self.assertRaises(ValueError):
            self.send(action='delete_profile', profile_id=self.en, confirmed=True)
        self.send(action='close_profile')
        with self.assertRaises(ValueError):
            self.send(action='delete_profile', profile_id=self.en)
        self.send(action='delete_profile', profile_id=self.en, confirmed=True)
        self.assertEqual([p['id'] for p in self.storage.list_profiles()], [self.es])
        self.assertEqual(PersonalVocabulary(self.storage, self.es).stats()['saved'], 1)


    def test_quick_rating_without_reveal_and_back(self):
        self.send(action='open_vocabulary',profile_id=self.en)
        card=self.send(action='vocabulary_start')['offline_vocabulary']['card']
        self.assertNotIn('answer',card)
        self.send(action='vocabulary_quick_rate',card_id=card['id'])
        self.assertEqual(len(PersonalVocabulary(self.storage,self.en).history(self.word['id'])),1)
        with self.assertRaises(ValueError):
            self.send(action='vocabulary_quick_rate',card_id=card['id'])
        self.assertNotIn('offline_vocabulary',self.send(action='vocabulary_close'))
