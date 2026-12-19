"""One optional, delayed bank review before new guided lesson material."""
from datetime import timedelta

if __package__:
    from .learning import REVIEW_DAYS, iso, parse
    from .lesson_planner import written_normalize
    from .guided_vocab_signals import recent_ratings,weak_rating
else:
    from learning import REVIEW_DAYS, iso, parse
    from lesson_planner import written_normalize
    from guided_vocab_signals import recent_ratings,weak_rating

SCHEMA = """
CREATE TABLE IF NOT EXISTS guided_bank_reviews (
 profile TEXT NOT NULL, route_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
 route_hash TEXT NOT NULL, task_id TEXT NOT NULL, binding_hash TEXT NOT NULL,
 presented_at TEXT NOT NULL, completed_at TEXT,
 result TEXT CHECK(result IN ('recalled','needs_review','skipped')),
 PRIMARY KEY(profile,route_id,lesson_id),
 CHECK((completed_at IS NULL) = (result IS NULL))
);
"""

NOTICE = ("Короткое повторение. Введи только выражение вместо пропуска. "
          "После запятой уже написано имя. Задание можно пропустить.")
CARDINAL_NOTICE = "Короткое повторение. Задание можно пропустить."
CHOICE_NOTICE = "Короткое повторение. Выбери подходящий вариант."
RETENTION_LESSON = "retention/"


class GuidedReview:
    def __init__(self, planner):
        self.planner = planner
        self.store = planner.store
        self.contract = self.store.course.guided_skills

    def _opening_lesson(self, db):
        done,deferred=self.planner._state(db)
        if self.planner._pending_reply(db,done):
            return None
        action=self.planner._next(done,deferred)
        if action["action"] == "guided_route_complete" and self.planner.plan.next_phase is None:
            return RETENTION_LESSON + self.store._now().date().isoformat()
        if action["action"] != "guided_step" or action["lesson_completed_steps"] or action["deferred_steps"]:
            return None
        if self.planner._provider_resume_matches(db,action["step"]["id"]):
            return None
        if self.planner.pedagogical_memory.state_in(db,action["step"]["id"])["assisted"]:
            return None
        if action["step"]["kind"]=="conversation" and self.planner._dialogue_draft(db,action["step"]):
            return None
        return action["lesson"]["id"]

    def _current(self, db, lesson):
        plan = self.planner.plan
        row = db.execute(
            "SELECT * FROM guided_bank_reviews WHERE profile=? AND route_id=? AND lesson_id=?",
            (self.planner.profile, plan.route_id, lesson)).fetchone()
        if row:
            card = self.contract.reviews.get(row["task_id"])
            valid_hashes={self._lesson_hash(lesson)}
            if lesson.startswith(RETENTION_LESSON):
                # Previously the base route could already have been the last
                # lesson. Its reserved review remains valid after an append.
                valid_hashes.add(plan.base_digest)
            if row["route_hash"] not in valid_hashes or card is None or card.fingerprint != row["binding_hash"]:
                raise ValueError("Guided review contract changed; explicit migration required")
        return row

    def _lesson_hash(self, lesson):
        plan = self.planner.plan
        if lesson.startswith(RETENTION_LESSON):
            return plan.digest
        first = next(l["steps"][0]["id"] for l in plan.lessons if l["id"] == lesson)
        return plan.step_digest(first)

    def _model_dates(self, db):
        exposure = {}
        plan = self.planner.plan
        while plan is not None:
            links = self.contract.lexical_models.get(plan.route_id, {})
            if links or plan.route_id in self.contract.bindings:
                done = self.planner._completed_for(db, plan)
                observations = self.planner._observations(db, done, plan)
                for observation in observations:
                    target = links.get(observation["step_id"])
                    if target:
                        observed = parse(observation["observed_at"])
                        exposure[target] = max(observed, exposure.get(target, observed))
                for row in self.planner._skill_observations(db, observations, plan):
                    if row["evidence"] == "exposure":
                        target = row["skill_id"]
                        observed = parse(row["observed_at"])
                        exposure[target] = max(observed, exposure.get(target, observed))
            plan = plan.previous
        return exposure

    def _due(self, db, now):
        exposure = self._model_dates(db)
        history = {}
        for row in db.execute(
                "SELECT task_id,binding_hash,presented_at,completed_at,result FROM guided_bank_reviews "
                "WHERE profile=? ORDER BY presented_at,rowid", (self.planner.profile,)):
            card = self.contract.reviews.get(row["task_id"])
            if card is None or row["binding_hash"] != card.fingerprint:
                raise ValueError("Guided review history requires explicit migration")
            history.setdefault(row["task_id"], []).append(row)
        candidates = []
        ratings=recent_ratings(db,self.planner.profile,self.contract,now)
        for card in self.contract.reviews.values():
            if not set(card.requires) <= exposure.keys():
                continue
            rows = history.get(card.task, [])
            latest = rows[-1] if rows else None
            previous = max(exposure[sid] for sid in card.requires)
            streak = 0
            needs_review = False
            if latest:
                previous = max(previous, parse(latest["completed_at"] or latest["presented_at"]))
                needs_review = latest["result"] == "needs_review"
                for row in reversed(rows):
                    if row["result"] != "recalled":
                        break
                    streak += 1
            due = previous + timedelta(days=REVIEW_DAYS[min(streak, len(REVIEW_DAYS)-1)])
            if due <= now:
                mode="written_reception" if card.options else "written_production"
                reported=weak_rating(ratings,card.target,mode,since=previous)
                candidates.append((not needs_review,not reported,due,card.task))
        return min(candidates)[3] if candidates else None

    def offer(self, expected_lesson):
        """Reserve at most one eligible card per lesson, resuming it after restart."""
        if not self.contract.reviews or "written_response" not in getattr(self.store, "capabilities", ()):
            return None
        with self.store._transaction() as db:
            lesson = self._opening_lesson(db)
            if lesson is None or ((expected_lesson is None and not lesson.startswith(RETENTION_LESSON))
                                  or (expected_lesson is not None and lesson != expected_lesson)):
                return None
            if self.planner.adaptation.occupied(db,lesson):
                return None
            row = self._current(db, lesson)
            if row:
                if row["completed_at"]:
                    return None
                task_id = row["task_id"]
            else:
                now = self.store._now()
                task_id = self._due(db, now)
                if task_id is None:
                    return None
                card = self.contract.reviews[task_id]
                db.execute(
                    "INSERT INTO guided_bank_reviews VALUES (?,?,?,?,?,?,?,NULL,NULL)",
                    (self.planner.profile, self.planner.plan.route_id, lesson,
                     self._lesson_hash(lesson), task_id, card.fingerprint, iso(now)))
            card = self.contract.reviews[task_id]
            task = self.store.course.public_task(card.owner or card.target, task_id)
            if card.options:
                notice=CHOICE_NOTICE
            else:
                notice=CARDINAL_NOTICE if self.contract.skills[card.target].kind=="cardinal" else NOTICE
            return {"lesson":lesson,"task":task_id,"prompt":task["prompt"],"instruction":notice,
                    "options":list(card.options)}

    def resolve(self, lesson, task_id, *, answer=None, skip=False):
        if type(skip) is not bool or (skip and answer is not None):
            raise ValueError("Invalid guided review response")
        if not skip and (not isinstance(answer, str) or not answer.strip() or len(answer) > 160):
            return "invalid_input"
        with self.store._transaction() as db:
            if self._opening_lesson(db) != lesson:
                return "stale"
            row = self._current(db, lesson)
            if row is None or row["task_id"] != task_id or row["completed_at"]:
                return "stale"
            card = self.contract.reviews[task_id]
            label = self.contract.skills[card.target].label
            result = "skipped"
            if not skip:
                if card.options:
                    if answer not in card.options:
                        return "invalid_input"
                    correct=answer==card.expected
                else:
                    correct=written_normalize(answer).rstrip(".!?").casefold()==label.casefold()
                result="recalled" if correct else "needs_review"
            now = self.store._now()
            if now < parse(row["presented_at"]):
                raise ValueError("Guided review response predates presentation")
            db.execute("UPDATE guided_bank_reviews SET completed_at=?,result=? "
                       "WHERE profile=? AND route_id=? AND lesson_id=?",
                       (iso(now), result, self.planner.profile, self.planner.plan.route_id, lesson))
            return result

    def snapshot(self):
        with self.store._connection() as db:
            rows = db.execute(
                "SELECT task_id,lesson_id,binding_hash,presented_at,completed_at,result "
                "FROM guided_bank_reviews WHERE profile=? AND route_id=? ORDER BY presented_at,rowid",
                (self.planner.profile, self.planner.plan.route_id))
            result = []
            for row in rows:
                card = self.contract.reviews.get(row["task_id"])
                if card is None or row["binding_hash"] != card.fingerprint:
                    raise ValueError("Guided review history requires explicit migration")
                result.append({k: row[k] for k in ("task_id","lesson_id","presented_at","completed_at","result")})
                result[-1].update(skill_id=card.target, route_id=self.planner.plan.route_id,
                                  mode="written_reception" if card.options else "written_production",
                                  independent_mastery=False)
            return result
