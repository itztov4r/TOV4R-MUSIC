import unittest
from store import Store
from automod import content_reason,incident,escalation,AutoMod,AutoModCommands,policy_count,protected
import discord
from types import SimpleNamespace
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
        self.assertIsNone(incident(s,1,2,3,5,"Message flood",110))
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
        a=AutoMod(SimpleNamespace())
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
        a=AutoMod(SimpleNamespace())
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="",raw_mentions=[],raw_role_mentions=[],mention_everyone=False)
        for t in range(14):
            m.content=str(t)
            self.assertIsNone(a.reason(m,s.config(1),now=t/2))
        m.content="14"
        self.assertEqual(a.reason(m,s.config(1),now=7),"Message flood")
        s.db.close()

    def test_flood_and_repetition(self):
        s=Store(":memory:")
        a=AutoMod(SimpleNamespace())
        m=SimpleNamespace(guild=SimpleNamespace(id=1),author=SimpleNamespace(id=2),content="Repeated long message",raw_mentions=[],raw_role_mentions=[],mention_everyone=False)
        for t in range(5): self.assertIsNone(a.reason(m,s.config(1),now=t))
        self.assertEqual(a.reason(m,s.config(1),now=5),"Repeated messages")
        self.assertIsNone(a.reason(m,s.config(1),edited=True,now=6))
        self.assertEqual({c.name for c in AutoModCommands.__cog_app_commands__},{"mod_history","mod_dismiss"})
        s.db.close()
