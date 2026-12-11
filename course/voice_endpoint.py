"""Frame-level endpoint policy for a learner who pauses to think."""
import math

class EndOfTurn:
    def __init__(self,*,silence_ms=2500,frame_ms=32,max_seconds=60):
        if type(silence_ms) is not int or not 1000<=silence_ms<=5000:
            raise ValueError("Invalid end-of-turn silence")
        if type(max_seconds) is not int or not 1<=max_seconds<=60 or frame_ms<=0:
            raise ValueError("Invalid capture bound")
        self.silence_limit=math.ceil(silence_ms/frame_ms)
        self.total_limit=math.floor(max_seconds*1000/frame_ms)
        self.reset()
    def reset(self):
        self.total=0
        self.quiet=0
        self.reason=None
    def push(self,quiet):
        self.total+=1
        self.quiet=self.quiet+1 if quiet else 0
        self.reason="limit" if self.total>=self.total_limit else "silence" if self.quiet>=self.silence_limit else None
        return self.reason
