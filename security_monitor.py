"""Guild-scoped raid and audit monitoring with deduplicated actor-specific signals."""
from collections import defaultdict, deque
import time

class SecurityMonitor:
    def __init__(self):
        self.events=defaultdict(deque)
        self.alerted={}
        self.raid_until={}
        self.actor_events=defaultdict(deque)
        self.actor_alerted={}
        self.voice_events={}
        self.voice_alerted={}
    def observe(self,guild,kind,now=None):
        now=time.monotonic() if now is None else now
        limit,window={'join':(8,30),'destructive':(5,30),'bot':(1,60),'bot_burst':(4,30),'mentions':(1,60)}[kind]
        key=(guild,kind)
        q=self.events[key]
        q.append(now)
        while q and now-q[0]>window: q.popleft()
        if len(q)<limit: return False
        if kind in ('join','bot_burst'): self.raid_until[guild]=now+120
        if now-self.alerted.get(key,float('-inf'))<60: return False
        self.alerted[key]=now
        return True
    def observe_actor(self,guild,actor,kind,entry_id,now=None):
        """Count distinct audit entries for a single actor, never aggregate people."""
        now=time.monotonic() if now is None else now
        limit={'destructive':5,'moderation':10,'creation':8,'permissions':5,'bot_add':1}[kind]
        key=(guild,actor,kind)
        q=self.actor_events[key]
        while q and now-q[0][0]>30: q.popleft()
        if any(eid==entry_id for _,eid in q): return False
        q.append((now,entry_id))
        while len(q)>256: q.popleft()
        if len(q)<limit or now-self.actor_alerted.get(key,float('-inf'))<60: return False
        self.actor_alerted[key]=now
        return True
    def observe_voice(self,guild,user,before,after,now=None):
        """Count actual connection/disconnection, not mute changes or room transfers."""
        if (before is None)==(after is None): return False
        now=time.monotonic() if now is None else now
        key=(guild,user)
        q=self.voice_events.setdefault(key,deque(maxlen=6))
        while q and now-q[0][0]>20: q.popleft()
        if q and q[-1][1]==(before,after): return False
        q.append((now,(before,after)))
        if len(q)<6 or now-self.voice_alerted.get(key,float('-inf'))<60: return False
        self.voice_alerted[key]=now
        return True
    def backup_allowed(self,guild,now=None):
        now=time.monotonic() if now is None else now
        return not self.paused(guild,now) and not any(
            key[0]==guild and now-at<120 for key,at in self.actor_alerted.items())
    def paused(self,guild,now=None):
        now=time.monotonic() if now is None else now
        return self.raid_until.get(guild,0)>now
    def clear(self,guild):
        for mapping in (self.events,self.alerted,self.actor_events,self.actor_alerted,self.voice_events,self.voice_alerted):
            for key in list(mapping):
                if key[0]==guild: del mapping[key]
        self.raid_until.pop(guild,None)
    def prune(self,now=None):
        now=time.monotonic() if now is None else now
        for key,q in list(self.events.items()):
            if not q or now-q[-1]>120: del self.events[key]
        for key,at in list(self.alerted.items()):
            if now-at>120: del self.alerted[key]
        for key,q in list(self.actor_events.items()):
            if not q or now-q[-1][0]>120: del self.actor_events[key]
        for key,at in list(self.actor_alerted.items()):
            if now-at>=120: del self.actor_alerted[key]
        for key,q in list(self.voice_events.items()):
            if not q or now-q[-1][0]>20: del self.voice_events[key]
        for key,at in list(self.voice_alerted.items()):
            if now-at>=60: del self.voice_alerted[key]
        for guild,until in list(self.raid_until.items()):
            if until<=now: del self.raid_until[guild]
