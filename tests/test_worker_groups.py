import copy
import json
from pathlib import Path
import unittest

from worker_groups import configure

class WorkerGroupsTest(unittest.TestCase):
    def test_existing_slots_are_shared_and_exclusive(self):
        manifest = Path(__file__).resolve().parents[1] / "examples/qwen4-worker-groups.json"
        groups = json.loads(manifest.read_text())
        entries = [{"model_info": {"id": slot}, "model_name": group["tier"], "litellm_params": {}}
                   for group in groups.values() for slot in group["deployments"]]
        config = {"model_list": entries}
        self.assertEqual(len(groups), 9)
        self.assertEqual(len(entries), 14)
        configure(config, groups)
        self.assertEqual(configure(copy.deepcopy(config), groups), config)
        self.assertEqual(len(config["model_list"]), 14)
        wrong = {**groups, "duplicate": next(iter(groups.values()))}
        with self.assertRaises(ValueError):
            configure(config, wrong)
