"""Local advisory memory for repeated, supported acoustic contrast cues.

This is uncalibrated model evidence, never a pronunciation grade. No audio,
logits, transcripts, posterior values or inferred proficiency are retained.
"""
from datetime import timedelta
from collections import Counter

if __package__:
    from .guided_acoustics import REFERENCES,CUES,CONTRASTS,target_key
    from .learning import iso
else:
    from guided_acoustics import REFERENCES,CUES,CONTRASTS,target_key
    from learning import iso

SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_acoustic_cues(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 step_hash TEXT NOT NULL, expected_phone TEXT NOT NULL, observed_phone TEXT NOT NULL,
 observed_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
"""


class GuidedPhoneticMemory:
    def __init__(self,planner):
        self.planner=planner
        self.store=planner.store

    def record(self,step_id,result):
        """One reviewed, supported contrast per completed exact imitation."""
        p=self.planner
        item=p.plan.steps.get(step_id)
        if item is None or item[1]["kind"]!="model" or result.status!="cue":
            return False
        refs={tuple(r.split()) for r in REFERENCES.get(target_key(item[1]["cue"]),())}
        expected,observed=result.expected,result.observed
        if not isinstance(expected,tuple) or not isinstance(observed,tuple) or expected not in refs or len(expected)!=len(observed):
            return False
        changed=[(a,b) for a,b in zip(expected,observed) if a!=b]
        if len(changed)!=1:
            return False
        phone,contrast=changed[0]
        if phone not in CUES or contrast not in CONTRASTS.get(phone,()):
            return False
        key=(p.profile,p.plan.route_id,step_id)
        digest=p.plan.step_digest(step_id)
        with self.store._transaction() as db:
            row=db.execute("SELECT route_hash,source,observation,transcript_reviewed "
                           "FROM guided_step_observations WHERE profile=? AND route_id=? AND step_id=?",key).fetchone()
            if (not row or row["route_hash"]!=digest or row["source"]!="speech"
                    or row["observation"]!="transcript_match" or row["transcript_reviewed"]!=1):
                return False
            db.execute("INSERT OR IGNORE INTO guided_acoustic_cues VALUES (?,?,?,?,?,?,?)",
                       (*key,digest,phone,contrast,iso(self.store._now())))
        return True

    def reminder(self,step_id,*,already_reminded=()):
        """At most one relevant local cue, only in authored phonetic rehearsal.

        Two distinct prior imitations in the past 30 days are required.
        Single/uncertain acoustic results do not affect future instruction.
        """
        p=self.planner
        item=p.plan.steps.get(step_id)
        binding=p.skill_bindings.get(step_id)
        if item is None or item[1]["kind"]!="model" or binding is None or binding.mode!="phonetic_rehearsal":
            return None
        variants=REFERENCES.get(target_key(item[1]["cue"]),())
        if not variants:
            return None
        target_phones=set.intersection(*(set(v.split()) for v in variants))
        counts=Counter()
        cutoff=iso(self.store._now()-timedelta(days=30))
        with self.store._connection() as db:
            db.execute("BEGIN")
            p._pending_step(db,step_id)
            for plan in p.adaptation._plans():
                for row in db.execute(
                    "SELECT step_id,step_hash,expected_phone,observed_phone FROM guided_acoustic_cues "
                    "WHERE profile=? AND route_id=? AND observed_at>=?",
                    (p.profile,plan.route_id,cutoff)):
                    sid=row["step_id"]
                    if sid not in plan.steps or row["step_hash"]!=plan.step_digest(sid):
                        raise ValueError("Acoustic cue source changed; explicit migration required")
                    phone,contrast=row["expected_phone"],row["observed_phone"]
                    if phone not in CUES or contrast not in CONTRASTS.get(phone,()):
                        raise ValueError("Invalid persisted acoustic contrast")
                    if (plan.route_id,sid)!=(p.plan.route_id,step_id) and phone in target_phones:
                        counts[(phone,contrast)]+=1
        ranked=sorted(((-count,phone,contrast) for (phone,contrast),count in counts.items()
                       if count>=2 and phone not in already_reminded))
        if not ranked:
            return None
        _,phone,_=ranked[0]
        return phone,CUES[phone]
