import copy
import json
from pathlib import Path
import unittest

from worker_groups import configure

class WorkerGroupsTest(unittest.TestCase):
    def test_existing_slots_are_shared_and_exclusive(self):
        manifest = Path(__file__).resolve().parents[1] / "examples/qwen4-worker-groups.json"
        groups = json.loads(manifest.read_text())
        entries = [{"model_info": {"id": slot}, "model_name": "old-speed", "litellm_params": {}}
                   for group in groups.values() for slot in group["deployments"]]
        config = {"model_list": entries + [{"model_info": {"id": "retired-loop"}, "model_name": "old-speed"}]}
        self.assertEqual(len(groups), 9)
        self.assertEqual(len(entries), 14)
        configure(config, groups)
        self.assertTrue(config["general_settings"]["cancel_on_disconnect"])
        self.assertEqual({d["model_name"] for d in config["model_list"]}, set(groups))
        for entry in entries:
            self.assertIn(entry["model_info"]["id"],groups[entry["model_name"]]["deployments"])
            params = entry["litellm_params"]
            if any(tag.endswith("-cpu") for tag in params["tags"]):
                self.assertEqual(params["stream_timeout"], 890)
            else:
                self.assertNotIn("stream_timeout", params)
        self.assertEqual(configure(copy.deepcopy(config), groups), config)
        self.assertEqual(len(config["model_list"]), 14)
        wrong = {**groups, "qwen4-duplicate-cpu": next(iter(groups.values()))}
        with self.assertRaises(ValueError):
            configure(config, wrong)
