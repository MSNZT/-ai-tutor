"""Модель-независимые регрессии сегментации; не запускаются агентом."""
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from course_stt_switch_segments import anchored_switch, partitions, replay, screen


def mixed_marker_pcm():
    # Неплоские отсчёты для заглушки декодера: знак различает два
    # фрагмента, вариация не даёт защите от постоянного сигнала
    # отбросить непустой сегмент. Это не синтетическая человеческая речь.
    marker=np.tile(np.array([.10,.14],dtype=np.float32),8000)
    return np.concatenate((marker,np.zeros(4800,dtype=np.float32),-marker))


class SegmentTests(unittest.TestCase):
    def test_only_local_script_change_with_anchors(self):
        self.assertTrue(anchored_switch('Как переводится М И Алекс','Как переводится Am I Alex?'))
        self.assertTrue(anchored_switch('Что значит ай эм здесь','Что значит I am здесь?'))
        self.assertTrue(anchored_switch('Как переводится М И Alex','Как переводится Am I Alex?'))
        self.assertFalse(anchored_switch('Как переводится I is Alex','Как переводится I am Alex?'))
        self.assertFalse(anchored_switch('Hello','Привет Hello'))
        self.assertFalse(anchored_switch('Как переводится М И Алекс','Что значит Am I Alex?'))
        self.assertFalse(anchored_switch('Как переводится М И Алекс','Как переводится Am I Alex 123?'))

    def test_partitions_cover_every_sample_and_short_untouched(self):
        a=np.r_[np.full(16000,.12),np.zeros(4800),np.full(16000,.12)].astype(np.float32)
        plans=partitions(a)
        self.assertEqual(len(plans),2)
        self.assertNotEqual(plans[0],plans[1])
        for p in plans:
            self.assertEqual(p[0],0);self.assertEqual(p[-1],len(a))
            self.assertTrue(all(y>x for x,y in zip(p,p[1:])))
            np.testing.assert_array_equal(np.concatenate([a[x:y] for x,y in zip(p,p[1:])]),a)
        self.assertEqual(partitions(a[:10000]),[])
        self.assertEqual(partitions(np.zeros(48000,dtype=np.float32)),[])

    def test_consensus_and_noise(self):
        a=mixed_marker_pcm()
        def decode(x, arm):
            self.assertEqual(arm,'baseline')
            if x.min()<-.05 and x.max()>.05:s='Как переводится М И Алекс'
            elif x.max()>.05:s='Как переводится'
            else:s='Am I Alex?'
            return dict(text=s,output=s,neutral_text=s,error=None,retry=0,ms=1.)
        r=replay(a,decode)
        self.assertTrue(r['changed']);self.assertEqual(r['candidate']['output'],'Как переводится Am I Alex?')
        self.assertEqual(r['calls'],5)
        def unexpected(*args):self.fail('Тишина не должна вызывать ASR')
        for flat in (np.zeros(48000,dtype=np.float32),np.full(48000,.12,dtype=np.float32)):
            r=replay(flat,unexpected)
            self.assertTrue(r['flat'])
            self.assertFalse(r['changed']);self.assertFalse(r['candidate']['output'])

    def test_disagree_or_empty_segment_keeps_full_transcript(self):
        a=mixed_marker_pcm()
        def decode(x,arm):
            if x.min()<-.05 and x.max()>.05:s='Как переводится М И Алекс'
            elif x.max()>.05:s='Как переводится'
            else:s=''
            return dict(text=s,output=s,neutral_text=s,error=None,retry=0,ms=1.)
        r=replay(a,decode)
        self.assertFalse(r['changed'])
        self.assertEqual(r['calls'],5)
        self.assertEqual([trial['output'] for trial in r['trials']],['',''])

    def test_conflicting_nonempty_splits_keep_full_transcript(self):
        a=mixed_marker_pcm()
        cut_lengths=[len(a)-cuts[1]+3200 for cuts in partitions(a)]
        self.assertEqual(len(cut_lengths),2)
        self.assertNotEqual(*cut_lengths)
        def decode(x,arm):
            if x.min()<-.05 and x.max()>.05:s='Как переводится М И Алекс'
            elif x.max()>.05:s='Как переводится'
            else:s='Am I Alex?' if len(x)==cut_lengths[0] else 'Am I Sam?'
            return dict(text=s,output=s,neutral_text=s,error=None,retry=0,ms=1.)
        r=replay(a,decode)
        self.assertEqual(r['calls'],5)
        self.assertEqual([trial['eligible'] for trial in r['trials']],[True,True])
        self.assertNotEqual(r['trials'][0]['output'],r['trials'][1]['output'])
        self.assertFalse(r['changed'])
        self.assertEqual(r['candidate']['output'],r['baseline']['output'])

    def test_no_pass_without_human_or_on_regression(self):
        g=dict(gained=3,lost=0,new_bad=0,edits_before=5,edits_after=2,
               en_edits_before=3,en_edits_after=1,ru_edits_before=2,ru_edits_after=1,changed=3)
        self.assertFalse(screen({'synthetic_mixed':g})['promising'])
        self.assertTrue(screen({'synthetic_mixed':g,'human_mixed':g})['promising'])
        self.assertFalse(screen({'synthetic_mixed':g,'human_mixed':dict(g,new_bad=1)})['promising'])
