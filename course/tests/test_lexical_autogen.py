"""EC-52: paid generation is optional; all tests use a fake provider."""
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexical_autogen as auto


class LexicalAutogenTests(unittest.TestCase):
    def test_partition_has_no_singletons(self):
        for size in (2, 4, 16, 24):
            for count in range(2, 100):
                words=list(range(count))
                groups, leftover=auto.chunk_words(words,size)
                self.assertEqual([x for g in groups for x in g],words)
                self.assertFalse(leftover)
                self.assertTrue(all(2<=len(g)<=25 for g in groups))
        self.assertEqual(auto.chunk_words(["one"],16),([],["one"]))

    def test_reviewer_fails_closed(self):
        self.assertTrue(auto.review_approved({"approved":True,"issues":[]}))
        self.assertFalse(auto.review_approved({"approved":False,"issues":[{"word":"x","reason":"bad gloss"}]}))
        for bad in ({"approved":True,"issues":[{"word":"x","reason":"bad"}]},
                    {"approved":False,"issues":[]},{"approved":"true","issues":[]}):
            with self.assertRaises(ValueError):
                auto.review_approved(bad)

    def test_budget_resume_and_three_pass(self):
        plan={"chunks":[{"id":"a","level":"A1","words":["fixturechimney","fixturedoormat"]}]}
        calls=[]
        def fake(body):
            calls.append(body)
            return ({"groups":[{"test":True}],"deferred":[]} if len(calls)==1 else
                    {"packs":[]} if len(calls)==2 else {"approved":True,"issues":[]}), {
                "prompt_tokens":10,"completion_tokens":20}
        with tempfile.TemporaryDirectory() as d, \
             patch.object(auto,"validate_plan"),patch.object(auto,"generation_prompt",return_value="json"), \
             patch.object(auto.placement,"context",return_value={}),patch.object(auto.placement,"decode_wire",side_effect=lambda o,*args:o),patch.object(auto.placement,"assigned_context",return_value={}),patch.object(auto.placement,"validate",side_effect=lambda r,p,c,o,ctx:o), \
             patch.object(auto,"normalize_response",return_value=[{"test":True}]), \
             patch.object(auto,"preflight_generated_packs",return_value={}):
            work=Path(d)
            kwargs=dict(budget=1,max_calls=1,input_price=.3,output_price=1.2,client=fake)
            first=auto.generate(ROOT,work,plan,**kwargs)
            self.assertEqual(first["chunks"],{"placed":1})
            second=auto.generate(ROOT,work,plan,**kwargs)
            self.assertEqual(second["chunks"],{"awaiting_review":1})
            third=auto.generate(ROOT,work,plan,**kwargs)
            self.assertEqual(third["chunks"],{"approved":1})
            fourth=auto.generate(ROOT,work,plan,**kwargs)
            self.assertEqual(fourth["calls_this_run"],0)
            self.assertEqual(len(calls),3)
            self.assertEqual([b["model"] for b in calls],
                             [auto.PRO_MODEL,auto.FLASH_MODEL,auto.PRO_MODEL])
            self.assertEqual([b["thinking"]["type"] for b in calls],
                             ["disabled","disabled","disabled"])
            self.assertEqual(third["by_model"][auto.PRO_MODEL]["calls"],2)
            self.assertEqual(third["by_model"][auto.FLASH_MODEL]["calls"],1)

    def test_no_paid_call_under_budget(self):
        plan={"chunks":[{"id":"a","level":"A1","words":["x","y"]}]}
        with tempfile.TemporaryDirectory() as d, \
             patch.object(auto,"validate_plan"),patch.object(auto.placement,"context",return_value={}):
            def forbidden(body):
                self.fail("Provider called despite budget")
            r=auto.generate(ROOT,Path(d),plan,budget=.0000001,max_calls=1,
                            input_price=.3,output_price=1.2,client=forbidden)
            self.assertEqual(r["calls_this_run"],0)

    def test_network_failure_stops_further_calls(self):
        plan={"chunks":[{"id":"a","level":"A1","words":["x","y"]},
                         {"id":"b","level":"A1","words":["z","w"]}]}
        with tempfile.TemporaryDirectory() as d, \
             patch.object(auto,"validate_plan"),patch.object(auto.placement,"context",return_value={}):
            calls=[]
            def fail(body):
                calls.append(body)
                raise OSError("fake connection error")
            r=auto.generate(ROOT,Path(d),plan,budget=1,max_calls=10,
                            input_price=.3,output_price=1.2,client=fail)
            self.assertEqual(len(calls),1)
            self.assertEqual(r["unknown_charge_calls"],1)
            self.assertEqual(r["chunks"],{"failed":1})

    def test_generation_cannot_add_or_omit_words(self):
        chunk={"id":"a","level":"A1","words":["fixturechimney","fixturedoormat"]}
        pack={"level":"A1","phase":"a1.phase.01","outcome_id":"en.a1.lexis.01.o01",
              "title":"Дом","scene":"Описываем дом.","context":"There is a fixturechimney and a fixturedoormat.",
              "question":"What can you see?","items":[
                {"expression":"fixturechimney","meaning_ru":"дымоход","pos":"noun","example":"Look at the fixturechimney.",
                 "cloze":"There is a tall ___.","recall":"The old ___ needs repair."},
                {"expression":"fixturedoormat","meaning_ru":"коврик","pos":"noun","example":"Clean the fixturedoormat.",
                 "cloze":"Put a ___ here.","recall":"The ___ is dirty."}]}
        obj={"packs":[pack]}
        plan={"from_level":"A1","through":"A1"}
        assignment={"groups":[{"level":"A1","phase":pack["phase"],"outcome_id":pack["outcome_id"],
                    "items":[{**{k:i[k] for k in ("expression","meaning_ru","pos")},
                              "learning_target":"productive_target","prerequisite_ids":[]}
                             for i in pack["items"]]}],"deferred":[]}
        self.assertEqual(len(auto.normalize_response(ROOT,plan,chunk,assignment,copy.deepcopy(obj))),1)
        for wrong in ("house","fixturechimney"):
            bad=copy.deepcopy(obj)
            bad["packs"][0]["items"][1]["expression"]=wrong
            with self.assertRaises(ValueError):
                auto.normalize_response(ROOT,plan,chunk,assignment,bad)
        changed=copy.deepcopy(obj)
        changed["packs"][0]["items"][0]["meaning_ru"]="крыша"
        with self.assertRaises(ValueError):
            auto.normalize_response(ROOT,plan,chunk,assignment,changed)

    def test_a0_new_supplement_contract(self):
        from lexical_batch import plan
        b={"schema_version":1,"id":"regression_a_zero","provenance":"original_project_draft","packs":[{
            "level":"A0","phase":"a0.phase.03","outcome_id":"en.a0.lexis.03.o01","slug":"objects",
            "title":"Вещи","scene":"Послушай названия вещей.","context":"This is a fixturecup. This is a fixturebox.",
            "question":"This is a fixturecup.","items":[
                {"expression":"fixturecup","meaning_ru":"чашка","pos":"noun","example":"This is a fixturecup.",
                 "cloze":"It is a ___.","recall":"Here is a ___."},
                {"expression":"fixturebox","meaning_ru":"коробка","pos":"noun","example":"This is a fixturebox.",
                 "cloze":"It is a ___.","recall":"Here is a ___."}]}]}
        self.assertEqual(plan(ROOT,b)[0]["id"],"a0.extra.batch_regression_a_zero_objects")

    def test_placement_allows_deferral_but_not_loss_or_future_scope(self):
        plan={"from_level":"A0","through":"B2"}
        chunk={"id":"a","level":"A1","words":["fixturechimney","fixturedoormat"]}
        result={"groups":[],"deferred":[{"expression":w,"reason":"not suitable","suggested_level":"B1"}
                                        for w in chunk["words"]]}
        self.assertEqual(auto.placement.validate(ROOT,plan,chunk,result),result)
        bad=copy.deepcopy(result)
        bad["deferred"].pop()
        with self.assertRaises(ValueError):
            auto.placement.validate(ROOT,plan,chunk,bad)
        group={"level":"A1","phase":"a1.phase.01","outcome_id":"en.a1.lexis.01.o01",
               "items":[{"expression":w,"pos":"noun","meaning_ru":"предмет",
                         "learning_target":"productive_target","prerequisite_ids":["en.b2.grammar.01.o01"]}
                        for w in chunk["words"]]}
        with self.assertRaises(ValueError):
            auto.placement.validate(ROOT,plan,chunk,{"groups":[group],"deferred":[]})

    def test_receptive_review_and_extension_plan(self):
        from lexical_batch import plan
        from lexical_breadth_audit import inventory
        old=[s for s in inventory(ROOT,"C1") if s["expression"]=="hello"]
        self.assertTrue(old)
        self.assertTrue(all(s["level"]!="C1" for s in old))
        obj={"schema_version":1,"id":"regression_sense","provenance":"original_project_draft","packs":[{
            "level":"C1","phase":"", "outcome_id":"", "slug":"test",
            "title":"Тест","scene":"Разбираем контекст.",
            "context":"Say hello to the fixturewidget.","question":"What happened?","items":[
                {"expression":"hello","meaning_ru":"проверочный новый смысл","pos":"formula",
                 "example":"Hello, are you there?","cloze":"","recall":"She said hello to him.",
                 "learning_target":"receptive_first","extends_sense_ids":[s["id"] for s in old]},
                {"expression":"fixturewidget","meaning_ru":"устройство","pos":"noun",
                 "example":"The fixturewidget is here.","cloze":"","recall":"He found the fixturewidget.",
                 "learning_target":"receptive_first"}]}]}
        scope=auto.scopes(ROOT,"C1")[0]
        obj["packs"][0].update(phase=scope["phase"],outcome_id=scope["outcome_id"])
        result=plan(ROOT,obj)
        self.assertTrue(all(x["authored"]["learning_target"]=="receptive_first" for x in result[0]["items"]))
        obj["packs"][0]["items"][0]["meaning_ru"]=old[0]["meaning_ru"]
        obj["packs"][0]["items"][0]["pos"]=old[0]["pos"]
        with self.assertRaises(ValueError):
            plan(ROOT,obj)

    def test_explicit_placement_mode_never_generates(self):
        plan={"chunks":[{"id":"a","level":"A1","words":["x","y"],"kind":"new"}]}
        calls=[]
        def fake(body):
            calls.append(body)
            return {"groups":[{"test":True}],"deferred":[]},{}
        with tempfile.TemporaryDirectory() as d, \
             patch.object(auto,"validate_plan"),patch.object(auto.placement,"context",return_value={}), \
             patch.object(auto.placement,"decode_wire",side_effect=lambda o,*args:o), \
             patch.object(auto.placement,"validate",side_effect=lambda r,p,c,o,*args:o), \
             patch.object(auto,"placement_report",return_value={"placement_complete":True}):
            work=Path(d)
            kwargs=dict(budget=1,max_calls=10,input_price=.3,output_price=1.2,client=fake)
            with self.assertRaises(ValueError):
                auto.generate(ROOT,work,plan,mode="generate",**kwargs)
            r=auto.generate(ROOT,work,plan,mode="place",**kwargs)
            self.assertEqual(r["chunks"],{"placed":1})
            self.assertEqual(len(calls),1)
            self.assertTrue((work/"placement_report.json").is_file())
            auto.generate(ROOT,work,plan,mode="place",**kwargs)
            self.assertEqual(len(calls),1)

    def test_earliest_reference_band_ignores_tiny_incidental_occurrence(self):
        def row(values):
            return {"band_max":dict(zip(auto.LEVELS[1:],values))}
        self.assertEqual(auto.earliest_reference_band(row([50,30,20,90,100])),"A1")
        self.assertEqual(auto.earliest_reference_band(row([.1,10,20,80,100])),"A2")
        self.assertEqual(auto.earliest_reference_band(row([0,0,0,1,100])),"C1")
        self.assertIsNone(auto.earliest_reference_band(row([0,0,0,0,0])))

    def test_small_pilot_does_not_spill_beginner_words_into_advanced_levels(self):
        def row(word,values):
            return {"headword":word,"band_max":dict(zip(auto.LEVELS[1:],values)),
                    "total_max":max(values),"reference_pos":["NN"]}
        early=["earlyalpha","earlybeta","earlygama","earlydelta","earlyepsilon","earlyzeta"]
        rows=[row(w,[100-i,90,80,70,60]) for i,w in enumerate(early)]
        rows += [row("one",[500,200,100,50,20]),row("two",[490,200,100,50,20]),
                 row("lateralpha",[0,0,0,1,100]),row("laterbeta",[0,0,0,1,90])]
        existing={"levels":{level:{"cumulative_headwords":0} for level in auto.LEVELS},
                  "headwords":{},"grammar_focus":{"links":{}}}
        with patch.object(auto,"efllex_reference",return_value=(rows,"fixture")), \
             patch.object(auto,"fingerprint",return_value="fixture"), \
             patch.object(auto,"report",return_value=existing), \
             patch.object(auto,"covered_forms",return_value={"one","two"}):
            plan=auto.make_plan(ROOT,None,"fixture",per_level_limit=2)
            existing["levels"]["A0"]["cumulative_headwords"]=auto.policy(ROOT)["cumulative_headword_targets"]["A0"]
            filled=auto.make_plan(ROOT,None,"fixture",per_level_limit=2)
        groups={c["level"]:c["words"] for c in plan["chunks"]}
        self.assertEqual(groups["A0"],early[:2])
        self.assertEqual(groups["A1"],early[2:4])
        self.assertEqual(groups["C1"],["lateralpha","laterbeta"])
        self.assertNotIn("A2",groups)
        self.assertNotIn("B1",groups)
        self.assertNotIn("B2",groups)
        self.assertEqual(plan["summary"]["A1"]["remaining_band_candidates"],2)
        self.assertFalse({"one","two"} & {w for c in plan["chunks"] for w in c["words"]})
        filled_groups={c["level"]:c["words"] for c in filled["chunks"]}
        self.assertNotIn("A0",filled_groups)
        self.assertEqual(filled_groups["A1"],early[:2])
        self.assertEqual(filled_groups["C1"],groups["C1"])

    def test_number_records_are_covered_even_outside_headword_quota(self):
        p=auto.policy(ROOT)
        forms=auto.covered_forms(ROOT,p)
        self.assertTrue({"one","two","three"}<=forms)

    def test_hybrid_routing_and_separate_price_reservations(self):
        prices=auto.tariffs()
        self.assertEqual(prices[auto.PRO_MODEL],(1.32,3.96))
        self.assertEqual(prices[auto.FLASH_MODEL],(.30,1.20))
        for phase,model,thinking in (
            ("placement",auto.PRO_MODEL,"disabled"),
            ("generate",auto.FLASH_MODEL,"disabled"),
            ("review",auto.PRO_MODEL,"disabled"),
        ):
            body=auto.request_body("system","prompt",phase)
            self.assertEqual(body["model"],model)
            self.assertEqual(body["thinking"]["type"],thinking)
            self.assertEqual(body["response_format"],{"type":"json_object"})
            self.assertEqual(auto.request_estimate(body,prices),auto.estimate(body,*prices[model]))
            self.assertEqual("reasoning_effort" in body,thinking=="enabled")
            if thinking=="enabled":
                self.assertEqual(body["reasoning_effort"],"high")
        self.assertGreater(auto.PLACEMENT_MAX,4000)
        self.assertGreater(auto.REVIEW_MAX,2000)

    def test_placement_budget_uses_pro_not_flash_price(self):
        plan={"chunks":[{"id":"a","level":"A1","words":["x","y"]}]}
        with tempfile.TemporaryDirectory() as d, \
             patch.object(auto,"validate_plan"),patch.object(auto.placement,"context",return_value={}):
            body=auto.request_body(auto.placement.WIRE_SYSTEM,auto.canonical_json(auto.placement.wire_context({})[0]),"placement")
            prices=auto.tariffs()
            threshold=auto.estimate(body,*prices[auto.FLASH_MODEL])
            self.assertLess(threshold,auto.request_estimate(body,prices))
            def forbidden(body):
                self.fail("Pro call incorrectly budgeted at Flash price")
            result=auto.generate(ROOT,Path(d),plan,budget=threshold,max_calls=1,client=forbidden)
            self.assertEqual(result["calls_this_run"],0)

    def test_sse_complete_response_ignores_reasoning_and_collects_usage(self):
        def event(obj):
            return ("data: "+json.dumps(obj,ensure_ascii=False)+"\r\n\r\n").encode()
        raw=(b": keep-alive\r\n\r\n"+event({"choices":[{"index":0,"delta":{"reasoning_content":"private reasoning"},
                                                        "finish_reason":None}]})
             +event({"choices":[{"index":0,"delta":{"content":'{"meaning":"'},"finish_reason":None}]})
             +event({"choices":[{"index":0,"delta":{"content":'дом"}'},"finish_reason":None}]})
             +event({"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],
                     "usage":{"prompt_tokens":12,"completion_tokens":9,"completion_tokens_details":{"reasoning_tokens":5}}})
             +b"data: [DONE]\n\n")
        result,usage=auto.parse_deepseek_stream(io.BytesIO(raw))
        self.assertEqual(result,{"meaning":"дом"})
        self.assertEqual(usage,{"prompt_tokens":12,"completion_tokens":9,"reasoning_tokens":5})

    def test_sse_requires_terminal_stop_done_and_valid_json(self):
        def event(delta,reason):
            return ("data: "+json.dumps({"choices":[{"index":0,"delta":delta,
                "finish_reason":reason}]})+"\n\n").encode()
        good=event({"content":"{}"},None)
        stop=event({},"stop")
        done=b"data: [DONE]\n\n"
        for raw,error in (
            (good+stop,"stream_incomplete"),
            (good+done,"stream_incomplete"),
            (good+event({},"length")+done,"finish_length"),
            (event({"content":"{"},None)+stop+done,"invalid_final_json"),
            (b"data: {not json}\n\n","invalid_sse_json"),
            (b'data: {"error":{"message":"do not persist"}}\n\n',"provider_stream_error"),
            (b"data: partial","incomplete_sse_line"),
        ):
            with self.subTest(error=error):
                with self.assertRaisesRegex(auto.StreamResponseError,error):
                    auto.parse_deepseek_stream(io.BytesIO(raw))

    def test_sse_accepts_separate_usage_event(self):
        raw=(b'data: {"choices":[{"delta":{"content":"{}"},"finish_reason":null}]}\n\n'
             b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
             b'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":3}}\n\n'
             b'data: [DONE]\n\n')
        self.assertEqual(auto.parse_deepseek_stream(io.BytesIO(raw)),
                         ({},{"prompt_tokens":7,"completion_tokens":3}))

    def test_request_body_streaming_all_phases(self):
        for phase in ("placement","generate","review"):
            body=auto.request_body("system","prompt",phase)
            self.assertIs(body["stream"],True)
            self.assertEqual(body["stream_options"],{"include_usage":True})


    def test_numeric_scope_decodes_only_known_ids(self):
        plan={"from_level":"A0","through":"C1"}
        chunk={"id":"a","level":"A0","words":["fixturecup","fixturebox"]}
        ctx=auto.placement.context(ROOT,plan,chunk)
        wire,scopes,prereqs=auto.placement.wire_context(ctx)
        key=next(i for i,s in scopes.items() if s["level"]=="A0")
        items=[{"expression":w,"pos":"noun","meaning_ru":"предмет",
                "learning_target":"productive_target","prerequisites":[]} for w in chunk["words"]]
        response={"groups":[{"scope":key,"items":items}],"deferred":[]}
        decoded=auto.placement.decode_wire(response,scopes,prereqs)
        self.assertEqual(decoded["groups"][0]["phase"],scopes[key]["phase"])
        self.assertEqual(auto.placement.validate(ROOT,plan,chunk,decoded,ctx),decoded)
        for invalid in (True,0,9999,"1"):
            bad=copy.deepcopy(response)
            bad["groups"][0]["scope"]=invalid
            with self.assertRaisesRegex(ValueError,"Unknown numeric"):
                auto.placement.decode_wire(bad,scopes,prereqs)
        bad=copy.deepcopy(response)
        bad["groups"][0]["items"][0]["prerequisites"]=[99999]
        with self.assertRaisesRegex(ValueError,"Unknown numeric prerequisite"):
            auto.placement.decode_wire(bad,scopes,prereqs)
        self.assertLess(len(auto.canonical_json(wire)),len(auto.canonical_json(ctx)))

    def test_failed_only_checkpoint_migration_preserves_reserve(self):
        plan={"chunks":[]}
        prices=auto.tariffs()
        state={"contract":auto.checkpoint_contract(plan,prices,legacy=True),
               "plan_digest":auto.digest(plan),"calls":[{"phase":"placement","status":"failed_or_unknown",
                                                        "reserved_usd":.075}],
               "chunks":{"a":{"status":"failed","error":"Invalid placement scope"}}}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"):
            work=Path(d)
            auto.atomic_write(work/"state.json",state)
            result=auto.upgrade_place(ROOT,work,plan,prices)
            self.assertTrue(result["upgraded"])
            self.assertEqual(result["preserved_reserve_usd"],.075)
            self.assertEqual(auto.read(work/"state.before-compact-placement.json"),state)
            new=auto.read(work/"state.json")
            self.assertEqual(new["calls"],state["calls"])
            self.assertEqual(new["chunks"],state["chunks"])
            self.assertEqual(new["contract"],auto.checkpoint_contract(plan,prices))
            self.assertFalse(auto.upgrade_place(ROOT,work,plan,prices)["upgraded"])


    def test_singleton_placement_keeps_distinct_scopes(self):
        plan={"from_level":"A0","through":"C1"}
        chunk={"id":"a","level":"A0","words":["fixturecup","fixturebox"]}
        ctx=auto.placement.context(ROOT,plan,chunk)
        _,scopes,prereqs=auto.placement.wire_context(ctx)
        keys=[i for i,s in scopes.items() if s["level"]=="A0"][:2]
        self.assertEqual(len(keys),2)
        response={"groups":[{"scope":key,"items":[{"expression":w,"pos":"noun",
            "meaning_ru":meaning,"learning_target":"productive_target","prerequisites":[]}]}
            for key,w,meaning in zip(keys,chunk["words"],["чашка","коробка"])],"deferred":[]}
        decoded=auto.placement.decode_wire(response,scopes,prereqs)
        self.assertEqual(auto.placement.validate(ROOT,plan,chunk,decoded,ctx),decoded)
        self.assertEqual([len(g["items"]) for g in decoded["groups"]],[1,1])
        self.assertNotEqual(decoded["groups"][0]["outcome_id"],decoded["groups"][1]["outcome_id"])
        self.assertIn("A single suitable word is a valid group",auto.placement.WIRE_SYSTEM)

    def test_long_placement_group_is_split_without_loss(self):
        scope={"level":"A0","phase":"phase","outcome_id":"outcome"}
        items=[{"expression":f"fixture{i}","pos":"noun","meaning_ru":"предмет",
                "learning_target":"productive_target","prerequisites":[]} for i in range(6)]
        decoded=auto.placement.decode_wire({"groups":[{"scope":1,"items":items}],
                                            "deferred":[]},{1:scope},{})
        self.assertEqual([len(g["items"]) for g in decoded["groups"]],[5,1])
        self.assertEqual([i["expression"] for g in decoded["groups"] for i in g["items"]],
                         [i["expression"] for i in items])

    def test_singleton_supplement_full_staged_compile(self):
        from lexical_batch import run
        obj={"schema_version":1,"id":"regression_singleton","provenance":"original_project_draft",
             "packs":[{"level":"A0","phase":"a0.phase.03","outcome_id":"en.a0.lexis.03.o01",
                "slug":"object","title":"Один предмет","scene":"Послушай название предмета.",
                "context":"This is a fixturecup.","question":"This is a fixturecup.",
                "items":[{"expression":"fixturecup","meaning_ru":"чашка","pos":"noun",
                    "example":"This is a fixturecup.","cloze":"It is a ___.","recall":"Here is a ___."}]}]}
        result=run(ROOT,obj,apply=False)
        self.assertEqual(result["new_headwords"],1)
        self.assertEqual(result["new_senses"],1)
        self.assertEqual(result["new_packs"],1)
        self.assertFalse(result["applied"])

    def test_compact_checkpoint_migration_keeps_previous_backup_and_reserve(self):
        plan={"chunks":[]}
        prices=auto.tariffs()
        state={"contract":auto.checkpoint_contract(plan,prices,compact_v1=True),
               "plan_digest":auto.digest(plan),"calls":[{"phase":"placement","status":"received",
                    "reserved_usd":.0395274}],
               "chunks":{"a":{"status":"failed","error":"Placement groups require 2–5 items"}}}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"):
            work=Path(d)
            auto.atomic_write(work/"state.json",state)
            auto.atomic_write(work/"state.before-compact-placement.json",{"untouched":True})
            result=auto.upgrade_place(ROOT,work,plan,prices)
            self.assertTrue(result["upgraded"])
            self.assertEqual(auto.read(work/"state.before-singleton-placement.json"),state)
            self.assertEqual(auto.read(work/"state.before-compact-placement.json"),{"untouched":True})
            self.assertEqual(auto.read(work/"state.json")["calls"],state["calls"])

    def test_rejected_response_saved_before_validation(self):
        plan={"chunks":[{"id":"a","level":"A0","words":["x","y"]}]}
        answer={"groups":[{"scope":9999,"items":[]}],"deferred":[]}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"), \
             patch.object(auto.placement,"context",return_value={}):
            work=Path(d)
            result=auto.generate(ROOT,work,plan,budget=1,max_calls=1,
                                 client=lambda body:(answer,{"prompt_tokens":10}))
            self.assertEqual(result["chunks"],{"failed":1})
            state=auto.read(work/"state.json")
            self.assertEqual(state["calls"][0]["status"],"received")
            self.assertEqual(auto.read(work/state["calls"][0]["response_path"])["response"],answer)


    def test_explicit_grammar_forms_have_separate_review_lane(self):
        def row(w,n):
            return {"headword":w,"band_max":dict(zip(auto.LEVELS[1:],[n,n,n,n,n])),
                    "total_max":n,"reference_pos":["fixture"]}
        rows=[row("very",100),row("will",99),row("for",98),row("fixturecup",97),row("fixturebox",96)]
        existing=auto.report(ROOT)
        existing["levels"]["A1"]["cumulative_headwords"]=0
        with patch.object(auto,"efllex_reference",return_value=(rows,"fixture")), \
             patch.object(auto,"report",return_value=existing):
            plan=auto.make_plan(ROOT,None,"fixture",per_level_limit=2)
        words={w for c in plan["chunks"] for w in c["words"]}
        self.assertFalse(words&{"very","will","for"})
        self.assertTrue({"fixturecup","fixturebox"}<=words)
        queue={r["headword"]:r for r in plan["grammar_review"]}
        self.assertEqual(queue["very"]["covered_scope"]["outcome_id"],"en.a1.grammar.05.o04")
        self.assertEqual(queue["for"]["status"],"review_other_uses_separately_not_full_coverage")
        self.assertEqual(plan["selection_diagnostics"]["grammar_review_forms"],3)


    def test_selected_chunk_can_finish_all_phases_without_other_placements(self):
        plan={"chunks":[{"id":"a","level":"A0","words":["x","y"]},
                        {"id":"d","level":"B1","words":["z","w"]}]}
        calls=[]
        def fake(body):
            calls.append(body["model"])
            if len(calls)==1:
                return {"groups":[{"test":True}],"deferred":[]},{}
            if len(calls)==2:
                return {"packs":[]},{}
            return {"approved":True,"issues":[]},{}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"), \
             patch.object(auto.placement,"context",return_value={}), \
             patch.object(auto.placement,"decode_wire",side_effect=lambda o,*args:o), \
             patch.object(auto.placement,"validate",side_effect=lambda r,p,c,o,*args:o), \
             patch.object(auto.placement,"assigned_context",return_value={}), \
             patch.object(auto,"generation_prompt",return_value="json"), \
             patch.object(auto,"normalize_response",return_value=[{"test":True}]), \
             patch.object(auto,"preflight_generated_packs",return_value={}), \
             patch.object(auto,"placement_report",return_value={"placement_complete":False}):
            work=Path(d)
            kwargs=dict(budget=1,max_calls=2,client=fake,chunk_id="d")
            placed=auto.generate(ROOT,work,plan,mode="place",**kwargs)
            self.assertEqual(placed["selected_chunks"],["d"])
            self.assertEqual(placed["calls_this_run"],1)
            final=auto.generate(ROOT,work,plan,mode="generate",**kwargs)
            self.assertEqual(final["chunks"],{"approved":1})
            state=auto.read(work/"state.json")
            self.assertEqual(set(state["chunks"]),{"d"})
            self.assertEqual([c["chunk"] for c in state["calls"]],["d"]*3)
            self.assertEqual(calls,[auto.PRO_MODEL,auto.FLASH_MODEL,auto.PRO_MODEL])
            with self.assertRaisesRegex(ValueError,"Unknown or ambiguous chunk"):
                auto.generate(ROOT,work,plan,mode="place",budget=1,max_calls=1,client=fake,chunk_id="absent")
            self.assertEqual(len(calls),3)


    def test_editorial_repair_preserves_calls_and_requires_review(self):
        plan={"chunks":[{"id":"d","level":"B1","words":["x","y"]}]}
        prices=auto.tariffs()
        assignment={"groups":[{"test":True}],"deferred":[]}
        original={"chunk":"d","phase":"generate","response":{"packs":["bad"]}}
        state={"contract":auto.checkpoint_contract(plan,prices),"plan_digest":auto.digest(plan),
               "calls":[{"chunk":"d","phase":"generate","status":"received","reserved_usd":.01,
                         "response_path":"responses/call-000001.json"}],
               "chunks":{"d":{"status":"failed","error":"bad form","placement":assignment}}}
        revision={"chunk":"d","plan_digest":auto.digest(plan),"placement_digest":auto.digest(assignment),
                  "source_response_digest":auto.digest(original),"response":{"packs":["corrected"]}}
        packs=[{"items":[{"expression":"x"},{"expression":"y"}]}]
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"), \
             patch.object(auto,"normalize_response",return_value=packs), \
             patch.object(auto.batch,"run",return_value={"applied":False}) as compiler:
            work=Path(d)
            auto.atomic_write(work/"state.json",state)
            auto.atomic_write(work/"responses/call-000001.json",original)
            bad=copy.deepcopy(revision)
            bad["source_response_digest"]="wrong"
            with self.assertRaisesRegex(ValueError,"Source response differs"):
                auto.repair_generation(ROOT,work,plan,prices,bad)
            self.assertEqual(auto.read(work/"state.json"),state)
            compiler.assert_not_called()
            compiler.side_effect=ValueError("staged validation failed")
            with self.assertRaisesRegex(ValueError,"staged validation failed"):
                auto.repair_generation(ROOT,work,plan,prices,revision)
            self.assertEqual(auto.read(work/"state.json"),state)
            compiler.side_effect=None
            result=auto.repair_generation(ROOT,work,plan,prices,revision)
            self.assertEqual(result["paid_calls"],0)
            self.assertEqual(result["words"],2)
            updated=auto.read(work/"state.json")
            self.assertEqual(updated["calls"],state["calls"])
            self.assertEqual(updated["chunks"]["d"]["status"],"awaiting_review")
            self.assertEqual(updated["chunks"]["d"]["packs"],packs)
            self.assertEqual(auto.read(work/result["revision_path"])["previous_row"],state["chunks"]["d"])
            self.assertEqual(auto.read(work/"responses/call-000001.json"),original)
            self.assertEqual(compiler.call_args.kwargs,{"apply":False})


    def test_preflight_failure_never_charges_for_review(self):
        plan={"chunks":[{"id":"d","level":"B1","words":["x","y"]}]}
        calls=[]
        def fake(body):
            calls.append(body["model"])
            return {"packs":[]},{}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"), \
             patch.object(auto.placement,"context",return_value={}), \
             patch.object(auto.placement,"validate",side_effect=lambda r,p,c,o,*args:o), \
             patch.object(auto,"generation_prompt",return_value="json"), \
             patch.object(auto,"normalize_response",return_value=[{"test":True}]), \
             patch.object(auto,"preflight_generated_packs",side_effect=ValueError("real compiler rejection")):
            work=Path(d)
            state={"contract":auto.checkpoint_contract(plan,auto.tariffs()),"plan_digest":auto.digest(plan),
                   "calls":[],"chunks":{"d":{"status":"placed","placement":{"groups":[{}],"deferred":[]}}}}
            auto.atomic_write(work/"state.json",state)
            auto.generate(ROOT,work,plan,budget=1,max_calls=2,mode="generate",client=fake)
            self.assertEqual(calls,[auto.FLASH_MODEL])
            row=auto.read(work/"state.json")["chunks"]["d"]
            self.assertEqual(row["failure_phase"],"preflight")
            self.assertIn("packs",row)

    def test_review_transport_retry_preserves_flash_and_rejection_stops(self):
        plan={"chunks":[{"id":"d","level":"B1","words":["x","y"]}]}
        calls=[]
        def fake(body):
            calls.append(body["model"])
            if len(calls)==1:
                return {"packs":[]},{}
            if len(calls)==2:
                raise OSError("interrupted review")
            return {"approved":False,"issues":[{"word":"x","reason":"meaning mismatch"}]},{}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"), \
             patch.object(auto.placement,"context",return_value={}), \
             patch.object(auto.placement,"validate",side_effect=lambda r,p,c,o,*args:o), \
             patch.object(auto.placement,"assigned_context",return_value={}), \
             patch.object(auto,"generation_prompt",return_value="json"), \
             patch.object(auto,"normalize_response",return_value=[{"test":True}]), \
             patch.object(auto,"preflight_generated_packs",return_value={}):
            work=Path(d)
            state={"contract":auto.checkpoint_contract(plan,auto.tariffs()),"plan_digest":auto.digest(plan),
                   "calls":[],"chunks":{"d":{"status":"placed","placement":{"groups":[{}],"deferred":[]}}}}
            auto.atomic_write(work/"state.json",state)
            kw=dict(budget=1,max_calls=2,mode="generate",client=fake)
            auto.generate(ROOT,work,plan,**kw)
            self.assertEqual(auto.read(work/"state.json")["chunks"]["d"]["failure_phase"],"review")
            auto.generate(ROOT,work,plan,retry_failed=True,**kw)
            self.assertEqual(calls,[auto.FLASH_MODEL,auto.PRO_MODEL,auto.PRO_MODEL])
            rejected=auto.read(work/"state.json")["chunks"]["d"]
            self.assertEqual(rejected["failure_phase"],"review_rejected")
            self.assertIn("packs",rejected)
            auto.generate(ROOT,work,plan,retry_failed=True,**kw)
            self.assertEqual(len(calls),3)


    def test_review_route_migration_preserves_failure_and_budget(self):
        plan={"chunks":[{"id":"d","level":"B1","words":["x","y"]}]}
        prices=auto.tariffs()
        state={"contract":auto.checkpoint_contract(plan,prices,review_v1=True),
               "plan_digest":auto.digest(plan),"calls":[{"phase":"review","status":"failed_or_unknown",
                                                        "reserved_usd":.0714384}],
               "chunks":{"d":{"status":"failed","failure_phase":"review","error":"finish_length",
                              "placement":{"groups":[{}],"deferred":[]},"packs":[{"test":True}]}}}
        with tempfile.TemporaryDirectory() as d,patch.object(auto,"validate_plan"), \
             patch.object(auto.placement,"validate"),patch.object(auto,"raw_generated_packs",return_value={}), \
             patch.object(auto,"normalize_response",return_value=[{"test":True}]):
            work=Path(d)
            auto.atomic_write(work/"state.json",state)
            result=auto.upgrade_review(ROOT,work,plan,prices)
            self.assertTrue(result["upgraded"])
            self.assertEqual(result["paid_calls"],0)
            self.assertEqual(auto.read(work/"state.before-bounded-review.json"),state)
            new=auto.read(work/"state.json")
            self.assertEqual(new["calls"],state["calls"])
            self.assertEqual(new["chunks"],state["chunks"])
            self.assertEqual(new["contract"],auto.checkpoint_contract(plan,prices))
            body=auto.request_body("system","prompt","review")
            self.assertEqual(body["model"],auto.PRO_MODEL)
            self.assertEqual(body["thinking"]["type"],"disabled")
            self.assertNotIn("reasoning_effort",body)
            self.assertFalse(auto.upgrade_review(ROOT,work,plan,prices)["upgraded"])
