import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tutor_metrics import summarize

class TutorMetricsTests(unittest.TestCase):
    def test_missing_usage_is_not_zero_and_routes_are_counted(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"report.jsonl"
            def write(rows):
                p.write_text("\n".join(json.dumps(r) for r in rows))
            rows=[{"type":"event","stage":"tutor_route","route":"exact"},
                  {"type":"event","stage":"tutor_route","route":"semantic"},
                  {"type":"event","stage":"provider","duration_ms":100},
                  {"type":"event","stage":"provider","duration_ms":200}]
            write(rows)
            x=summarize([p])
            self.assertEqual(x["semantic_share"],.5)
            self.assertEqual(x["sessions_missing_final_usage"],1)
            self.assertIsNone(x["reported_cloud_estimate_usd"])
            write(rows+[{"type":"usage","transport_attempts":{"deepseek":3,"local":0},
                         "cloud_tokens":{"unknown_requests":1},"estimated_peak_usd":.01}])
            x=summarize([p])
            self.assertEqual(x["transport_attempts"]["deepseek"],3)
            self.assertEqual(x["cloud_requests_unknown_usage"],1)
            self.assertEqual(x["latency_ms"]["provider"]["p95"],200)
            self.assertAlmostEqual(x["reported_cloud_estimate_usd"],.01)


    def test_practice_semantic_counts_as_model_routed_turn(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"report.jsonl"
            rows=[{"type":"event","stage":"tutor_route","route":route}
                  for route in ("exact","semantic","practice_match","practice_semantic")]
            p.write_text("\n".join(json.dumps(r) for r in rows))
            self.assertEqual(summarize([p])["semantic_share"],.5)
