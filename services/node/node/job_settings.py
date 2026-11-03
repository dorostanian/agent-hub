"""Model and effort per scheduled job. The hub sends them per job; the node keeps them in
`job-settings.json` next to provider-state.json, keyed by the job's prompt text:
`{"[scheduled] mail-watch": {"model": "sonnet", "effort": "medium"}}`.

`tagged` adds them to that prompt: `[scheduled] mail-watch [model sonnet] [effort medium]`. Both
ways a job reaches the assistant use it: the node for a prompt typed from the app, and
assistant/bin/assistant-prompt (launchd) by running this file as a script. Only stdlib, so it also
runs without the node's environment.
"""

import json
import sys
from pathlib import Path

FILE = "job-settings.json"
MODELS = ("haiku", "sonnet", "opus", "fable")
LEVELS = ("low", "medium", "high", "xhigh", "max")


def load(directory: Path | None) -> dict:
    if not directory:
        return {}
    try:
        data = json.loads((directory / FILE).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(directory: Path, settings: dict) -> None:
    path = directory / FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(settings))
    temp.replace(path)


def by_prompt(jobs: dict, prompts: dict[str, str]) -> dict:
    """The hub's settings per job name as settings per prompt text; `prompts` = job -> prompt.
    Unknown models and levels are left out."""
    out = {}
    for job, prompt in prompts.items():
        conf = jobs.get(job)
        if not isinstance(conf, dict):
            continue
        conf = {
            "model": conf.get("model") if conf.get("model") in MODELS else None,
            "effort": conf.get("effort") if conf.get("effort") in LEVELS else None,
        }
        conf = {k: v for k, v in conf.items() if v}
        if conf:
            out[prompt] = conf
    return out


def tagged(text: str, settings: dict) -> str:
    """`text` plus ` [model <alias>] [effort <level>]` when it is a job prompt with settings.
    Anything else comes back unchanged."""
    conf = settings.get(text.strip())
    if not text.startswith("[scheduled]") or not isinstance(conf, dict):
        return text
    tags = [f"[{key} {conf[key]}]" for key in ("model", "effort") if conf.get(key)]
    return " ".join([text.strip(), *tags])


if __name__ == "__main__":
    # assistant-prompt: job_settings.py <assistant dir> <text>
    print(tagged(sys.argv[2], load(Path(sys.argv[1]))))
