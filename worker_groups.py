"""Route each fleet slot by its host and processor, preserving signed checkpoint requests."""
import argparse
import json
import os
from pathlib import Path

import yaml


def configure(config, groups):
    deployments = {d["model_info"]["id"]: d for d in config["model_list"]}
    if len(deployments) != len(config["model_list"]):
        raise ValueError("Duplicate LiteLLM deployment ID")
    if not groups:
        raise ValueError("Empty fleet manifest")
    used = set()
    for name, group in groups.items():
        if not name.startswith("qwen4-") or not name.endswith(("-cpu", "-gpu")) or not group["deployments"]:
            raise ValueError(f"Invalid worker group {name}")
        if type(group.get("checkpoints", False)) is not bool:
            raise ValueError(f"Invalid checkpoint flag for {name}")
        for ident in group["deployments"]:
            dep = deployments.get(ident)
            if not dep or ident in used:
                raise ValueError(f"Deployment {ident} cannot serve {name}")
            if dep["model_info"].get("allow_fail_open") is True:
                raise ValueError(f"Placement requires fail-closed routing for {ident}")
            # A pre-existing placement tag must agree with the slot manifest.
            dep["model_name"] = name
            if group.get("checkpoints"):
                if not dep["litellm_params"].get("model", "").startswith("openai/"):
                    raise ValueError(f"Expected a private OpenAI-compatible endpoint for {ident}")
                dep["litellm_params"]["model"] = "openai/" + name
            used.add(ident)
            tags = dep["litellm_params"].setdefault("tags", [])
            if any(t.startswith("qwen4-") and t != name for t in tags):
                raise ValueError(f"Conflicting placement for {ident}")
            if name not in tags:
                tags.append(name)
            if name.endswith("-cpu"):
                # Even a normal QCodex system prompt can take six minutes
                # before the first output token on a cold CPU.
                dep["litellm_params"].setdefault("timeout", 890)
                dep["litellm_params"].setdefault("stream_timeout", 890)
    # Exclude unregistered slots, including the retired loopback pool.
    config["model_list"] = [dep for ident, dep in deployments.items() if ident in used]
    router = config.setdefault("router_settings", {})
    router["enable_tag_filtering"] = True
    router["num_retries"] = 0
    for key in ("fallbacks", "default_fallbacks", "context_window_fallbacks", "content_policy_fallbacks",
                "model_group_alias"):
        if router.get(key):
            raise ValueError(f"Worker placement cannot use {key}")
    config.setdefault("general_settings", {})["cancel_on_disconnect"] = True
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("existing", type=Path)
    parser.add_argument("groups", type=Path)
    parser.add_argument("candidate", type=Path)
    opts = parser.parse_args()
    data = configure(yaml.safe_load(opts.existing.read_text()), json.loads(opts.groups.read_text()))
    # The source may contain private endpoints and credentials. Keep the candidate private.
    fd = os.open(opts.candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        yaml.safe_dump(data, stream, sort_keys=False)
