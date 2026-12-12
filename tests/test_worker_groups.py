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

    def test_signed_checkpoint_group_preserves_the_requested_model(self):
        names = ["qwen4-demo-gpu", "qwen4-demo-cpu", "qwen4-other-cpu"]
        slots = ["A", "B", "C"]
        groups = {name: {"deployments": [slot], "checkpoints": slot != "C"}
                  for name, slot in zip(names, slots)}
        config = {"model_list": [{"model_info": {"id": slot},
                                  "litellm_params": {"model": "openai/private"}}
                                 for slot in slots]}
        original = copy.deepcopy(config)
        result = configure(config, groups)
        self.assertEqual([row["litellm_params"]["model"] for row in result["model_list"]],
                         ["openai/qwen4-demo-gpu", "openai/qwen4-demo-cpu", "openai/private"])
        self.assertEqual(configure(copy.deepcopy(result), groups), result)
        bad = copy.deepcopy(original)
        bad["model_list"][0]["litellm_params"]["model"] = "unsupported/id"
        with self.assertRaises(ValueError):
            configure(bad, groups)
        groups[names[1]]["checkpoints"] = "false"
        with self.assertRaises(ValueError):
            configure(original, groups)
