import unittest
from security_monitor import SecurityMonitor

class SecurityTest(unittest.TestCase):
    def test_join_burst_isolation_and_expiry(self):
        m=SecurityMonitor()
        for x in range(7): self.assertFalse(m.observe(1,'join',100+x))
        self.assertTrue(m.observe(1,'join',108))
        self.assertTrue(m.paused(1,109))
        self.assertFalse(m.paused(2,109))
        self.assertFalse(m.observe(1,'join',110))
        self.assertFalse(m.paused(1,231))
        m.prune(300)
        self.assertFalse(m.events)
    def test_destructive_alert_and_clear(self):
        m=SecurityMonitor()
        for x in range(4): self.assertFalse(m.observe(1,'destructive',100+x))
        self.assertTrue(m.observe(1,'destructive',104))
        self.assertFalse(m.observe(2,'destructive',104))
        m.clear(1)
        self.assertFalse(m.observe(1,'destructive',105))
    def test_bot_alert_throttle(self):
        m=SecurityMonitor()
        self.assertTrue(m.observe(1,'bot',100))
        self.assertFalse(m.observe(1,'bot',101))
        self.assertTrue(m.observe(2,'bot',101))
        self.assertTrue(m.observe(1,'bot',161))

    def test_actor_isolation_dedup_and_expiry(self):
        m=SecurityMonitor()
        for x in range(4):
            self.assertFalse(m.observe_actor(1,10,'destructive',x,100+x))
        self.assertFalse(m.observe_actor(1,10,'destructive',3,104))
        self.assertFalse(m.observe_actor(1,11,'destructive',4,104))
        self.assertFalse(m.observe_actor(2,10,'destructive',4,104))
        self.assertTrue(m.observe_actor(1,10,'destructive',4,104))
        self.assertFalse(m.backup_allowed(1,105))
        self.assertTrue(m.backup_allowed(2,105))
        self.assertFalse(m.observe_actor(1,10,'destructive',5,105))
        m.prune(300)
        self.assertFalse(m.actor_events)
        self.assertTrue(m.backup_allowed(1,300))

    def test_bot_raid_pauses_verification(self):
        m=SecurityMonitor()
        for x in range(3): self.assertFalse(m.observe(1,'bot_burst',100+x))
        self.assertTrue(m.observe(1,'bot_burst',103))
        self.assertTrue(m.paused(1,104))
        self.assertFalse(m.paused(2,104))
        self.assertFalse(m.paused(1,224))

class VoiceSpamTest(unittest.TestCase):
    def test_voice_join_leave_only_and_guild_isolation(self):
        m=SecurityMonitor()
        self.assertFalse(m.observe_voice(1,2,10,20,now=0))
        self.assertFalse(m.observe_voice(1,2,10,10,now=1))
        for i in range(6):
            before,after=(None,10) if i%2==0 else (10,None)
            self.assertEqual(m.observe_voice(1,2,before,after,now=i+2),i==5)
        self.assertFalse(m.observe_voice(2,2,None,10,now=8))
        self.assertFalse(m.observe_voice(1,2,None,10,now=8))
        m.prune(now=100)
        self.assertFalse(m.voice_events)
        self.assertFalse(m.voice_alerted)
