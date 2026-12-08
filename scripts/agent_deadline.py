"""Shared monotonic deadline for the existing Agent development phase only."""
import time
from minisweagent.exceptions import TimeExceeded

class AgentDeadline:
    def __init__(self,seconds):
        self.started=time.monotonic()
        self.expires=self.started+seconds if seconds>0 else None
    def remaining(self):
        if self.expires is None:return None
        left=self.expires-time.monotonic()
        if left<=0:
            raise TimeExceeded({'role':'exit','content':'TimeExceeded','extra':{'exit_status':'TimeExceeded','submission':''}})
        return left
    def timeout(self,maximum):
        left=self.remaining()
        return min(maximum,left) if left is not None else maximum
    def sleep(self,seconds):
        time.sleep(self.timeout(seconds))
        self.remaining()
