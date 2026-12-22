"""Full diagnostic forms backed by the same exposure and evidence ledger.

No separate artifact storage, no raw answers retained. Legacy AssessmentStore
is not part of this ledger: do not mix it with this API for a real profile.
Report only after explicit completion; abandoned items stay exposed.
"""
import uuid
import json
if __package__:
    from .assessment import AssessmentPackage
    from .unified_diagnostics import UnifiedExposureStore
    from .grammar_diagnostics import profile_ok,utc,stamp
else:
    from assessment import AssessmentPackage
    from unified_diagnostics import UnifiedExposureStore
    from grammar_diagnostics import profile_ok,utc,stamp

class UnifiedExamStore:
    def __init__(self,diagnostics):
        if not isinstance(diagnostics,UnifiedExposureStore):
            raise TypeError("UnifiedExposureStore required")
        self.d=diagnostics
        self.package=AssessmentPackage(diagnostics.diagnostic.root,allow_draft=True)
    def catalog(self,profile,level=None):
        profile_ok(profile)
        result=[]
        with self.d._connection() as db:
            exposed={r["task"] for r in db.execute("SELECT task FROM exposures WHERE profile=?",(profile,))}
            forms={r["form_id"]:r["status"] for r in db.execute("SELECT form_id,status FROM unified_forms WHERE profile=?",(profile,))}
            for f in self.package.catalog(level):
                tasks=self.package.public_form(f["id"])["tasks"]
                blocked=[{"task_id":t["id"],"missing":r["missing"]} for t in tasks
                         if not (r:=self.d.readiness(t["outcome_id"],"initial",form=True))["ready"]]
                seen=sum(t["id"] in exposed for t in tasks)
                result.append({**f,"status":forms.get(f["id"],"not_started"),"exposed_items":seen,
                               "blocked_items":blocked,"ready":not blocked and not seen and f["id"] not in forms})
        return result
    def _get(self,db,profile,form_attempt_id):
        profile_ok(profile)
        row=db.execute("SELECT * FROM unified_forms WHERE id=? AND profile=?",(form_attempt_id,profile)).fetchone()
        if not row:
            raise ValueError("Unknown exam form for profile")
        return row
    def _items(self,db,form_attempt_id):
        return db.execute("SELECT i.*,e.completed_at,e.rating,e.assisted,e.response_sha256,m.dimension_ratings,m.technical_failure FROM unified_form_items i LEFT JOIN exposures e ON e.id=i.exposure_id LEFT JOIN modality_observations m ON m.exposure_id=e.id WHERE i.form_attempt_id=? ORDER BY i.position",(form_attempt_id,)).fetchall()
    def start(self,profile,form_id):
        profile_ok(profile)
        form=self.package.public_form(form_id)
        for t in form["tasks"]:
            if self.d.diagnostic.task_id(t["outcome_id"],"initial")!=t["id"]:
                raise ValueError("Exam task identity differs from diagnostic catalogue")
            self.d._check_presentation(self.d.diagnostic.public_task(t["id"]),form=True)
        now=stamp(utc(self.d.clock()))
        aid=uuid.uuid4().hex
        with self.d._transaction() as db:
            self.d._check_practice_access(db,profile)
            if self.d._active_form(db,profile):
                raise ValueError("Resume or abandon active exam form")
            if db.execute("SELECT 1 FROM exposures WHERE profile=? AND completed_at IS NULL",(profile,)).fetchone():
                raise ValueError("Finish or abandon active diagnostic")
            if db.execute("SELECT 1 FROM unified_forms WHERE profile=? AND form_id=?",(profile,form_id)).fetchone():
                raise ValueError("Exam form already started")
            seen={r["task"] for r in db.execute("SELECT task FROM exposures WHERE profile=?",(profile,))}
            if seen & {t["id"] for t in form["tasks"]}:
                raise ValueError("Exam form contains previously exposed items")
            db.execute("INSERT INTO unified_forms VALUES (?,?,?,?,?,NULL)",(aid,profile,form_id,"active",now))
            db.executemany("INSERT INTO unified_form_items(form_attempt_id,position,outcome,task) VALUES (?,?,?,?)",
                [(aid,n,t["outcome_id"],t["id"]) for n,t in enumerate(form["tasks"],1)])
        return aid
    def state(self,profile,form_attempt_id):
        with self.d._connection() as db:
            row=self._get(db,profile,form_attempt_id)
            items=self._items(db,form_attempt_id)
            return {"form_attempt_id":form_attempt_id,"form_id":row["form_id"],"status":row["status"],
                    "completed_items":sum(i["completed_at"] is not None for i in items),
                    "total_items":len(items),"level_awarded":None}
    def present(self,profile,form_attempt_id):
        with self.d._connection() as db:
            row=self._get(db,profile,form_attempt_id)
            if row["status"]!="active":
                raise ValueError("Exam form not active")
            item=next((i for i in self._items(db,form_attempt_id) if i["completed_at"] is None),None)
            if item is None:
                raise ValueError("All items submitted; complete form")
        return self.d._present(profile,item["outcome"],"initial",form_attempt_id=form_attempt_id)
    def submit(self,profile,form_attempt_id,exposure_id,*,artifacts,ratings,assisted,reviewer,
               technical_failure=False):
        # Shared implementation checks active form ownership within the write
        # transaction, validates all modality requirements and stores only hashes.
        self.d._record_evidence(profile,exposure_id,artifacts=artifacts,ratings=ratings,
            assisted=assisted,reviewer=reviewer,technical_failure=technical_failure,
            form_attempt_id=form_attempt_id)
        return self.state(profile,form_attempt_id)
    def complete(self,profile,form_attempt_id):
        now=stamp(utc(self.d.clock()))
        with self.d._transaction() as db:
            row=self._get(db,profile,form_attempt_id)
            if row["status"]!="active":
                raise ValueError("Exam form not active")
            if any(i["completed_at"] is None for i in self._items(db,form_attempt_id)):
                raise ValueError("All exam items must be submitted")
            db.execute("UPDATE unified_forms SET status='complete',closed_at=? WHERE id=?",(now,form_attempt_id))
        return self.report(profile,form_attempt_id)
    def report(self,profile,form_attempt_id):
        with self.d._connection() as db:
            row=self._get(db,profile,form_attempt_id)
            if row["status"]!="complete":
                raise ValueError("Report withheld until form complete")
            items=[]
            for i in self._items(db,form_attempt_id):
                task=self.d.diagnostic.public_task(i["task"])
                reasons=[]
                if i["assisted"]:
                    reasons.append("assisted")
                if i["technical_failure"]:
                    reasons.append("technical_failure")
                if not i["response_sha256"] or i["rating"]=="ungraded":
                    reasons.append("ungraded")
                items.append({"task_id":i["task"],"outcome_id":i["outcome"],"domain":task["domain"],
                    "observation_status":"ungraded" if reasons else "provisional_observation",
                    "ratings":{} if reasons else json.loads(i["dimension_ratings"] or "{}"),"reasons":reasons})
        return {"form_id":row["form_id"],"items":items,"level_awarded":None,
                "mastery_updates":[],"calibration_status":"not_calibrated"}
    def abandon(self,profile,form_attempt_id):
        now=stamp(utc(self.d.clock()))
        with self.d._transaction() as db:
            row=self._get(db,profile,form_attempt_id)
            if row["status"]!="active":
                raise ValueError("Exam form not active")
            for i in self._items(db,form_attempt_id):
                if i["exposure_id"] is not None and i["completed_at"] is None:
                    db.execute("UPDATE diagnostic_playbacks SET completed_at=?,successful=0 WHERE exposure_id=? AND completed_at IS NULL",(now,i["exposure_id"]))
                    db.execute("INSERT INTO modality_observations VALUES (?,?,?,?)",(i["exposure_id"],"{}","{}",1))
                    db.execute("UPDATE exposures SET completed_at=?,rating='ungraded',assisted=0,reviewer='abandoned' WHERE id=?",(now,i["exposure_id"]))
            db.execute("UPDATE unified_forms SET status='abandoned',closed_at=? WHERE id=?",(now,form_attempt_id))
