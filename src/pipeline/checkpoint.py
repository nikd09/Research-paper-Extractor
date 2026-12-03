"""
Keeps the finished steps of a paper that did not complete, so the next run
carries on where it stopped instead of spending the daily quota again on
steps that already worked (typically: extract succeeded, then verify failed
because every model was "high demand").

Stored in <output>/_unfinished/<paper>/ and deleted once the paper's three
result files are written. Thrown away if the PDF or the research topic
changed in between, since the saved steps would no longer match.
"""

import json
import shutil
from pathlib import Path

from src.utils.logger import Logger

STAGES = ["extract", "verify", "crosscheck", "escalate", "rag"]


class Checkpoint:

    def __init__(self, output_dir: str, base_name: str, paper_id: str, pack_id: str):
        self.dir = Path(output_dir) / "_unfinished" / base_name
        self.meta_path = self.dir / "progress.json"
        self.paper_id = paper_id
        self.pack_id = pack_id
        self.meta = {"paper_id": paper_id, "pack_id": pack_id, "done": [], "models": {}, "seconds": 0.0}

        if self.meta_path.exists():
            try:
                saved = json.loads(self.meta_path.read_text(encoding="utf-8"))
            except Exception:
                saved = None
            if saved and saved.get("paper_id") == paper_id and saved.get("pack_id") == pack_id:
                self.meta = saved
            else:
                Logger.warning("[resume] Saved steps belong to another file or topic -- starting this paper fresh.")
                self.clear()

    def done(self, stage: str) -> bool:
        return stage in self.meta["done"]

    def last_done(self):
        return next((s for s in reversed(STAGES) if self.done(s)), None)

    def load(self, stage: str, model_cls):
        return model_cls.model_validate_json((self.dir / f"{stage}.json").read_text(encoding="utf-8"))

    def save(self, stage: str, obj, model_call_log: dict, seconds: float):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{stage}.json").write_text(obj.model_dump_json(indent=2), encoding="utf-8")
        if stage not in self.meta["done"]:
            self.meta["done"].append(stage)
        self.meta["models"] = dict(model_call_log)
        self.meta["seconds"] = round(seconds, 2)
        self.meta_path.write_text(json.dumps(self.meta, indent=2), encoding="utf-8")

    def clear(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        parent = self.dir.parent
        if parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
