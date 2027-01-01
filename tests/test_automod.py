import unittest
from store import Store
from automod import content_reason,incident,escalation,AutoMod,AutoModCommands,policy_count,protected
import discord
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock
from datetime import datetime, timezone
from collections import defaultdict
import asyncio
import time
from automod import second_warning_pending

def make_automod():
    return AutoMod(SimpleNamespace(add_listener=Mock()))
class AutoModTest(unittest.TestCase):
    def test_filters(self):
        s=Store(":memory:")
        cfg=s.config(1)
        self.assertIsNone(content_reason(cfg,"https://example.org"))
        cfg["anti_links"]=True
        self.assertEqual(content_reason(cfg,"https://example.org"),"External link")
        cfg["blocked_words"]="blocked"
        self.assertEqual(content_reason(cfg,"BLOCKED"),"Blocked word")
        cfg["security_enabled"]=True
        self.assertIsNone(content_reason(cfg,"hello",8))
        self.assertIsNone(content_reason(cfg,"@everyone / @here",0,True))
        self.assertEqual(content_reason(cfg,"hello",12),"Mass mentions")
        self.assertIsNone(content_reason(cfg,"unblocked"))
        self.assertEqual(content_reason(cfg,"(blocked)!"),"Blocked word")
        s.db.close()
    def test_scope_cooldown_dismissal(self):
        s=Store(":memory:")
        iid,n=incident(s,1,2,3,4,"Message flood",100)
        self.assertEqual(n,1)
        self.assertIsNone(incident(s,1,2,3,5,"Message flood",104))
        self.assertIsNone(incident(s,1,2,3,4,"Message flood",140))
        self.assertEqual(incident(s,2,2,3,4,"Message flood",140)[1],1)
        s.run("UPDATE automod_incidents SET dismissed=1 WHERE id=?",(iid,))
        self.assertEqual(incident(s,1,2,3,6,"Message flood",140)[1],1)
        self.assertEqual([escalation(x) for x in (1,2,3,5)],[0,0,1,5])
        s.db.close()
    def test_three_strike_policy_isolated_and_nonretroactive(self):
        s=Store(":memory:")
        incident(s,1,2,3,4,"Message flood",100)
        self.assertFalse(s.config(1)["ban_after_3"])
        cfg={"ban_after_3":True,"automod_ban_start":120000}
        for msg,t in [(5,140),(6,180),(7,220)]:
            incident(s,1,2,3,msg,"Message flood",t)
        self.assertEqual(policy_count(s,1,2,cfg,220),3)
        self.assertEqual(policy_count(s,2,2,cfg,220),0)
        self.assertEqual(policy_count(s,1,2,{"ban_after_3":True,"automod_ban_start":200000},220),1)
        s.run("UPDATE automod_incidents SET dismissed=1 WHERE guild=1 AND message=6")
        self.assertEqual(policy_count(s,1,2,cfg,220),2)
        s.run("UPDATE automod_incidents SET action='banned' WHERE guild=1 AND message=7")
        self.assertEqual(policy_count(s,1,2,cfg,220),0)
        self.assertEqual(policy_count(s,1,2,cfg,220+86401),0)
        s.update(1,{"ban_after_3":True})
        self.assertGreater(s.config(1)["automod_ban_start"],0)
        s.update(1,{"ban_after_3":False})
        self.assertEqual(s.config(1)["automod_ban_start"],0)
        s.db.close()
    def test_only_owner_and_bots_are_exempt(self):
        guild=SimpleNamespace(owner_id=1)
        m=SimpleNamespace(bot=False,id=2,guild=guild,guild_permissions=discord.Permissions.none())
        self.assertFalse(protected(m))
        for flag in ("administrator","manage_guild","manage_messages","manage_roles","moderate_members","ban_members","kick_members"):
            m.guild_permissions=discord.Permissions(**{flag:True})
            self.assertFalse(protected(m),flag)
        m.id=1
        self.assertTrue(protected(m))
        guild.owner_id=3
        self.assertFalse(protected(m))
        m.bot=True
        self.assertTrue(protected(m))

    def test_six_real_broadcast_messages_within_minute(self):
        s=Store(":memory:")
        cfg=s.config(1)
        cfg["security_enabled"]=True
        cfg["antispam"]=False
        a=make_automod()
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="@everyone @here",raw_mentions=[],raw_role_mentions=[],mention_everyone=True,id=100)
        for t in range(5):
            m.id=100+t
            self.assertIsNone(a.reason(m,cfg,now=t*8))
        self.assertIsNone(a.reason(m,cfg,edited=True,now=35))
        self.assertIsNone(a.reason(m,cfg,now=36)) # duplicate delivery
        m.id=105
        self.assertEqual(a.reason(m,cfg,now=40),"Mass mentions")
        m.id=106
        self.assertIsNone(a.reason(m,cfg,now=101))
        m.guild.id=2
        self.assertIsNone(a.reason(m,cfg,now=102))
        a.prune(now=170)
        self.assertFalse(a.pings)
        s.db.close()
    def test_flood_threshold(self):
        s=Store(":memory:")
        a=make_automod()
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="",raw_mentions=[],raw_role_mentions=[],mention_everyone=False)
        for t in range(5):
            m.content=str(t)
            m.id=t
            self.assertIsNone(a.reason(m,s.config(1),now=t/2))
        m.content="5"
        m.id=5
        self.assertEqual(a.reason(m,s.config(1),now=2.5),"Message flood")
        s.db.close()

    def test_flood_and_repetition(self):
        s=Store(":memory:")
        a=make_automod()
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="Repeated long message",raw_mentions=[],raw_role_mentions=[],mention_everyone=False)
        for t in range(2):
            m.id=t
            self.assertIsNone(a.reason(m,s.config(1),now=t))
        self.assertIsNone(a.reason(m,s.config(1),now=1.5)) # duplicate event
        m.id=2
        self.assertEqual(a.reason(m,s.config(1),now=2),"Repeated messages")
        self.assertIsNone(a.reason(m,s.config(1),edited=True,now=3))
        self.assertEqual({c.name for c in AutoModCommands.__cog_app_commands__},{"mod_history","mod_dismiss","blacklist_add","blacklist_remove","blacklist_list"})
        s.db.close()

    def test_sustained_spam_strikes_faster_but_not_instantly(self):
        s=Store(":memory:")
        cfg={"ban_after_3":True,"automod_ban_start":90000}
        self.assertEqual(incident(s,1,2,3,100,"Repeated messages",100)[1],1)
        self.assertIsNone(incident(s,1,2,3,101,"Message flood",104.9))
        self.assertEqual(incident(s,1,2,3,102,"Message flood",105)[1],2)
        self.assertEqual(incident(s,1,2,3,103,"Message flood",110)[1],3)
        self.assertEqual(policy_count(s,1,2,cfg,110),3)
        self.assertIsNone(incident(s,1,2,3,104,"Blocked word",130))
        s.db.close()

    def test_short_repeat_and_expiry(self):
        s=Store(":memory:")
        cfg=s.config(1)
        a=make_automod()
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="spam",raw_mentions=[],raw_role_mentions=[],mention_everyone=False)
        for t in (0,10,20,30):
            m.id=t
            self.assertIsNone(a.reason(m,cfg,now=t))
        m.id=31
        self.assertIsNone(a.reason(m,cfg,now=31))
        m.id=32
        self.assertEqual(a.reason(m,cfg,now=32),"Repeated messages")
        m.guild.id=2
        self.assertIsNone(a.reason(m,cfg,now=34))
        s.db.close()

    def test_second_warning_window_is_persistent_and_scoped(self):
        s=Store(":memory:")
        iid,_=incident(s,1,2,3,100,"Message flood",100)
        s.run("UPDATE automod_incidents SET timeout_until=160 WHERE id=?",(iid,))
        self.assertTrue(second_warning_pending(s,1,2,110,110))
        self.assertTrue(second_warning_pending(s,1,2,159,161))
        self.assertFalse(second_warning_pending(s,1,2,161,161))
        self.assertFalse(second_warning_pending(s,1,3,110,110))
        self.assertFalse(second_warning_pending(s,2,2,110,110))
        s.db.close()

class SecondWarningTest(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_once_for_second_strike(self):
        s=Store(":memory:")
        s.update(1,{"ban_after_3":True})
        cfg=s.config(1)
        now=time.time()
        s.update(1,{"automod_ban_start":int((now-100)*1000)})
        incident(s,1,2,3,100,"Message flood",now-20)
        iid,_=incident(s,1,2,3,101,"Message flood",now)
        guild=SimpleNamespace(id=1,owner_id=99,me=SimpleNamespace(top_role=10,guild_permissions=discord.Permissions(moderate_members=True)))
        member=SimpleNamespace(id=2,guild=guild,bot=False,top_role=1,guild_permissions=discord.Permissions.none(),timed_out_until=None,timeout=AsyncMock())
        guild.fetch_member=AsyncMock(return_value=member)
        a=AutoMod(SimpleNamespace(store=s,add_listener=Mock()))
        result=await a.second_warning_timeout(guild,member,iid)
        self.assertIn("timeout 1 min",result)
        member.timeout.assert_awaited_once()
        until=member.timeout.await_args.args[0].timestamp()
        self.assertAlmostEqual(until-time.time(),60,delta=2)
        self.assertTrue(second_warning_pending(s,1,2,now,time.time()))
        self.assertFalse(second_warning_pending(s,1,2,until+1,until+1))
        s.db.close()

class BroadcastSpamTest(unittest.TestCase):
    def test_many_broadcasts_in_one_message(self):
        s=Store(":memory:")
        cfg=s.config(1)
        cfg["security_enabled"]=True
        cfg["antispam"]=False
        a=make_automod()
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="@everyone "*5,raw_mentions=[],raw_role_mentions=[],mention_everyone=True,id=100)
        self.assertIsNone(a.reason(m,cfg,now=1))
        m.content="@everyone "*6
        m.id=101
        self.assertEqual(a.reason(m,cfg,now=2),"Mass mentions")
        m.content=("@everyone @here\n"*40).strip()
        m.mention_everyone=False
        m.id=102
        self.assertEqual(a.reason(m,cfg,now=3),"Mass mentions")
        self.assertEqual(a.reason(m,cfg,edited=True,now=4),"Mass mentions")
        cfg["security_enabled"]=False
        self.assertIsNone(a.reason(m,cfg,now=5))
        s.db.close()

    def test_nonpinging_examples_are_not_spam(self):
        s=Store(":memory:")
        cfg=s.config(1)
        cfg["security_enabled"]=True
        self.assertIsNone(content_reason(cfg,"Please avoid "+("@everyone "*7)))
        self.assertIsNone(content_reason(cfg,"```\n"+("@everyone "*7)+"\n```",mass=True))
        self.assertIsNone(content_reason(cfg,("\\@everyone "*7),mass=True))
        self.assertIsNone(content_reason(cfg,"@everyone meeting at 8",mass=True))
        self.assertEqual(content_reason(cfg,"Stop "+("@here "*6),mass=True),"Mass mentions")
        s.db.close()

class BlacklistTest(unittest.IsolatedAsyncioTestCase):
    async def test_restriction_warns_each_message_without_ban_strikes(self):
        from automod import blacklist_set, blacklist_get, blacklist_warn, blacklist_remove, blacklist_prune
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        self.assertEqual(blacklist_set(s,1,2,99,1,"temporary moderation",now=100),160)
        self.assertIsNone(blacklist_get(s,2,2,now=101))
        self.assertEqual(blacklist_warn(s,1,2,1000,now=101),(1,True,160))
        self.assertEqual(blacklist_warn(s,1,2,1001,now=102),(2,False,160))
        self.assertIsNone(blacklist_warn(s,1,2,1001,now=103))
        self.assertEqual(s.config(1)["ban_after_3"],False)
        self.assertEqual(s.all("SELECT * FROM automod_incidents"),[])
        self.assertIsNone(blacklist_get(s,1,2,now=160))
        blacklist_prune(s,160)
        self.assertEqual(s.all("SELECT * FROM chat_blacklist_messages"),[])
        blacklist_set(s,1,2,99,5,"test",now=200)
        self.assertTrue(blacklist_remove(s,1,2))
        self.assertIsNone(blacklist_get(s,1,2,now=201))

    async def test_message_deleted_and_warned_privately(self):
        from automod import blacklist_set,blacklist_get
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        guild=SimpleNamespace(id=1,owner_id=99,name="test")
        member=SimpleNamespace(id=2,guild=guild,bot=False,send=AsyncMock())
        a=AutoMod(SimpleNamespace(store=s,add_listener=Mock(),locks=defaultdict(asyncio.Lock)))
        blacklist_set(s,1,2,99,5,"test")
        for mid in (101,102):
            m=SimpleNamespace(guild=guild,author=member,id=mid,delete=AsyncMock())
            self.assertTrue(await a.handle(m))
            m.delete.assert_awaited_once()
        self.assertEqual(blacklist_get(s,1,2)["warnings"],2)
        member.send.assert_awaited_once()
        self.assertEqual(s.all("SELECT * FROM automod_incidents"),[])

class StricterSpamTest(unittest.TestCase):
    def test_normalization_and_normal_chat(self):
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        cfg=s.config(1)
        a=make_automod()
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="",raw_mentions=[],raw_role_mentions=[],mention_everyone=False,id=0)
        for t,body in enumerate(("hello","how are you","good thanks","see you later")):
            m.id=t
            m.content=body
            self.assertIsNone(a.reason(m,cfg,now=t))
        for t,body in enumerate(("SPAM","ｓｐａｍ","sp\u200bam"),start=20):
            m.id=t
            m.content=body
            actual=a.reason(m,cfg,now=t)
            self.assertEqual(actual,"Repeated messages" if t==22 else None)

    def test_mention_spam_cooldown_and_raid_limits(self):
        from automod import RaidWatch
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        self.assertEqual(incident(s,1,2,3,100,"Mass mentions",100)[1],1)
        self.assertIsNone(incident(s,1,2,3,101,"Mass mentions",104.9))
        self.assertEqual(incident(s,1,2,3,102,"Mass mentions",105)[1],2)
        r=RaidWatch()
        r.watch[2]=(1,120)
        for t in range(3):
            self.assertFalse(r.spam(2,1,t,"repeat",t))
        self.assertTrue(r.spam(2,1,3,"repeat",3))
