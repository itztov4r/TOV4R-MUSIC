import unittest
from collections import deque
from types import SimpleNamespace
from store import Store
from security_plus import profile_limits,media_reason,explicit_mentions,report_add,insult_reason,recovery_plan
from community_tools import save_backup

class SecurityPlusTest(unittest.TestCase):
    def setUp(self): self.s=Store(":memory:")
    def tearDown(self): self.s.db.close()
    def test_profiles(self):
        self.assertEqual(profile_limits(self.s.config(1)),(6,3,4))
        self.s.update(1,{"security_profile":"strict"})
        self.assertEqual(profile_limits(self.s.config(1)),(5,3,3))
        with self.assertRaises(ValueError): self.s.update(1,{"security_profile":"bad"})
    def test_media(self):
        q=deque()
        for i in range(3):
            m=SimpleNamespace(content="",id=i,attachments=[object()],stickers=[])
            self.assertEqual(media_reason(m,q,i,3),i==2)
        self.assertFalse(media_reason(m,q,3,3))
    def test_mentions(self):
        m=SimpleNamespace(content="hi <@123> \x60<@456>\x60",raw_mentions=[123,456],author=SimpleNamespace(id=1))
        self.assertEqual(explicit_mentions(m),{123})
    def test_reports(self):
        rid=report_add(self.s,1,2,3,"spam report",100)
        self.assertGreater(rid,0)
        with self.assertRaises(ValueError): report_add(self.s,1,2,3,"spam",101)
        self.assertGreater(report_add(self.s,2,2,3,"spam",101),rid)
    def test_insults(self):
        self.assertIsNone(insult_reason("hello friend"))
        self.assertEqual(insult_reason("va te faire foutre"),"Insult filter")
    def test_recovery_scope(self):
        bid=save_backup(self.s,1,{"guild":{"id":"1"},"roles":[{"id":"2","name":"Admin","managed":False,"is_everyone":False,"permissions":["administrator"]}],"channels":[]})
        g=SimpleNamespace(id=1,get_role=lambda x:None,get_channel=lambda x:None,roles=[],channels=[])
        self.assertEqual(len(recovery_plan(self.s,g,bid)),1)
        g.id=2
        with self.assertRaises(ValueError): recovery_plan(self.s,g,bid)

class WarningNoticeTest(unittest.IsolatedAsyncioTestCase):
    async def test_notice_only_for_real_removal(self):
        from unittest.mock import AsyncMock
        from security_plus import notify_warning_removed
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        s.update(1,{"language":"darija"})
        user=SimpleNamespace(send=AsyncMock())
        guild=SimpleNamespace(id=1,name="Example",get_member=lambda uid:user)
        bot=SimpleNamespace(store=s)
        self.assertFalse(await notify_warning_removed(bot,guild,2,0))
        user.send.assert_not_awaited()
        self.assertTrue(await notify_warning_removed(bot,guild,2,1,case_id=42))
        body=user.send.await_args.args[0]
        self.assertIn("T7yed lik 1 warn",body)
        self.assertIn("#42",body)

    async def test_closed_dm_does_not_raise(self):
        import discord
        from unittest.mock import AsyncMock
        from security_plus import notify_warning_removed
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        response=SimpleNamespace(status=403,reason="Forbidden")
        user=SimpleNamespace(send=AsyncMock(side_effect=discord.Forbidden(response,"DM closed")))
        guild=SimpleNamespace(id=1,name="Example",get_member=lambda uid:None)
        bot=SimpleNamespace(store=s,fetch_user=AsyncMock(return_value=user))
        self.assertFalse(await notify_warning_removed(bot,guild,2,2))
        bot.fetch_user.assert_awaited_once_with(2)

class SecurityV4Test(unittest.TestCase):
    def test_account_age_and_config(self):
        from datetime import timedelta
        from security_plus import account_age_hours
        import discord
        now=discord.utils.utcnow()
        self.assertAlmostEqual(account_age_hours(SimpleNamespace(created_at=now-timedelta(hours=48)),now),48)
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        self.assertEqual(s.config(1)["alt_age_hours"],72)
        with self.assertRaises(ValueError): s.update(1,{"alt_age_hours":0})
        s.update(1,{"alt_age_hours":24})
        self.assertEqual(s.config(2)["alt_age_hours"],72)

    def test_quarantine_only_matches_its_own_timeout(self):
        from datetime import timedelta
        from security_plus import quarantine_matches,quarantine_allowed
        import discord
        now=discord.utils.utcnow()
        until=now+timedelta(minutes=5)
        member=SimpleNamespace(id=2,bot=False,guild_permissions=discord.Permissions.none(),top_role=1,timed_out_until=until)
        guild=SimpleNamespace(owner_id=99,me=SimpleNamespace(top_role=5,guild_permissions=discord.Permissions(moderate_members=True)))
        row={"expires":until.timestamp()}
        self.assertTrue(quarantine_allowed(guild,member))
        self.assertTrue(quarantine_matches(member,row,now.timestamp()))
        member.timed_out_until=until+timedelta(minutes=1)
        self.assertFalse(quarantine_matches(member,row,now.timestamp()))
        member.guild_permissions=discord.Permissions(administrator=True)
        self.assertFalse(quarantine_allowed(guild,member))

class HealthAppealTest(unittest.TestCase):
    def test_appeal_scope_and_dedup(self):
        from automod import incident
        from security_plus import add_appeal
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        iid,_=incident(s,1,2,3,4,"Message flood",100)
        with self.assertRaises(ValueError): add_appeal(s,1,9,iid,"test reason",101)
        with self.assertRaises(ValueError): add_appeal(s,2,2,iid,"test reason",101)
        self.assertGreater(add_appeal(s,1,2,iid,"test reason",101),0)
        with self.assertRaises(ValueError): add_appeal(s,1,2,iid,"test reason",102)

    def test_score_is_configuration_only(self):
        import discord
        from security_plus import security_score
        s=Store(":memory:")
        self.addCleanup(s.db.close)
        g=SimpleNamespace(id=1,me=SimpleNamespace(guild_permissions=discord.Permissions.none()))
        self.assertEqual(security_score(s,g,100)["score"],0)
        s.update(1,{"security_enabled":True})
        self.assertEqual(security_score(s,g,100)["score"],50)

    def test_health(self):
        from security_plus import health_data
        import time
        bot=SimpleNamespace(is_ready=lambda:True,latency=.05,process_started=time.monotonic()-10)
        data=health_data(bot)
        self.assertTrue(data["online"])
        self.assertEqual(data["gateway_latency_ms"],50)
        self.assertGreaterEqual(data["uptime_seconds"],10)
