"""Модель-независимые регрессии сегментации; не запускаются агентом."""
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from course_stt_switch_segments import anchored_switch, partitions, replay, screen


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
        a=np.r_[np.full(16000,.12),np.zeros(4800),np.full(16000,-.12)].astype(np.float32)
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
        r=replay(np.zeros(48000,dtype=np.float32),unexpected)
        self.assertFalse(r['changed']);self.assertFalse(r['candidate']['output'])

    def test_disagree_or_empty_segment_keeps_full_transcript(self):
        a=np.r_[np.full(16000,.12),np.zeros(4800),np.full(16000,-.12)].astype(np.float32)
        def decode(x,arm):
            if x.min()<-.05 and x.max()>.05:s='Как переводится М И Алекс'
            elif x.max()>.05:s='Как переводится'
            else:s=''
            return dict(text=s,output=s,neutral_text=s,error=None,retry=0,ms=1.)
        self.assertFalse(replay(a,decode)['changed'])

    def test_no_pass_without_human_or_on_regression(self):
        g=dict(gained=3,lost=0,new_bad=0,edits_before=5,edits_after=2,
               en_edits_before=3,en_edits_after=1,ru_edits_before=2,ru_edits_after=1,changed=3)
        self.assertFalse(screen({'synthetic_mixed':g})['promising'])
        self.assertTrue(screen({'synthetic_mixed':g,'human_mixed':g})['promising'])
        self.assertFalse(screen({'synthetic_mixed':g,'human_mixed':dict(g,new_bad=1)})['promising'])
