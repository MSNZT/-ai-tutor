"""Reviewed local audio adapter; structural admission, not independent review.

Private index/recording scripts stay on the trusted side. Partial reviewed indexes
are valid, but invalid entries fail closed. Bytes are re-hashed at every use.
"""
from pathlib import Path
from copy import deepcopy
import hashlib
if __package__:
    from .audio_assets import verify_assets, recording_queue
else:
    from audio_assets import verify_assets, recording_queue

class ReviewedAudio:
    def __init__(self,root,asset_root,index):
        self.root=Path(root).resolve()
        self.asset_root=Path(asset_root).resolve()
        if self.asset_root.is_relative_to(self.root):
            raise ValueError("Keep recordings outside course package")
        self.manifest_hash=hashlib.sha256((self.root/"manifest.json").read_bytes()).hexdigest()
        index=deepcopy(index)
        report=verify_assets(self.root,self.asset_root,index)
        if report["errors"]:
            raise ValueError("Invalid reviewed asset index: "+"; ".join(report["errors"]))
        jobs={j["clip_id"]:j for j in recording_queue(self.root)["jobs"]}
        metrics={a["clip_id"]:a for a in report["assets"]}
        self._items={}
        for item in index["assets"]:
            cid=item["clip_id"]
            if cid not in metrics:
                raise ValueError("Asset not verified")
            self._items[cid]={"clip_id":cid,"task_id":jobs[cid]["task_id"],
                              "asset_sha256":item["sha256"],"script_sha256":item["script_sha256"],
                              "duration_s":metrics[cid]["duration_s"],"path":item["path"]}
    def available(self,clip_id,task_id):
        item=self._items.get(clip_id)
        return item is not None and item["task_id"]==task_id
    def info(self,clip_id,task_id):
        if not self.available(clip_id,task_id):
            raise ValueError("Reviewed clip unavailable for this task")
        return {k:v for k,v in self._items[clip_id].items() if k!="path"}
    def load(self,clip_id,task_id):
        info=self.info(clip_id,task_id)
        path=(self.asset_root/self._items[clip_id]["path"]).resolve()
        if not path.is_relative_to(self.asset_root) or path.suffix.lower()!=".wav":
            raise ValueError("Unsafe reviewed asset path")
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=info["asset_sha256"]:
            raise ValueError("Reviewed asset changed")
        return {**info,"wav":raw}
