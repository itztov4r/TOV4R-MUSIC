import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
import discord
from bot import OwnerCommandTree, owner_prefix_check, server_owner
class OwnerCommandsTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_actual_guild_owner(self):
        guild=SimpleNamespace(owner_id=10)
        owner=SimpleNamespace(id=10)
        admin=SimpleNamespace(id=20,guild_permissions=discord.Permissions(administrator=True))
        self.assertTrue(server_owner(guild,owner))
        self.assertFalse(server_owner(guild,admin))
        self.assertFalse(server_owner(None,owner))
        self.assertFalse(server_owner(SimpleNamespace(owner_id=20),owner))
        self.assertTrue(await owner_prefix_check(SimpleNamespace(guild=guild,author=owner)))
        self.assertFalse(await owner_prefix_check(SimpleNamespace(guild=guild,author=admin)))
    async def test_tree_denies_nonowner_privately(self):
        response=SimpleNamespace(is_done=lambda:False,send_message=AsyncMock(),autocomplete=AsyncMock())
        i=SimpleNamespace(guild=SimpleNamespace(owner_id=10),user=SimpleNamespace(id=20),type=discord.InteractionType.application_command,response=response)
        self.assertFalse(await OwnerCommandTree.interaction_check(None,i))
        self.assertTrue(response.send_message.await_args.kwargs["ephemeral"])
        i.user.id=10
        self.assertTrue(await OwnerCommandTree.interaction_check(None,i))
        i.user.id=20
        i.type=discord.InteractionType.autocomplete
        self.assertFalse(await OwnerCommandTree.interaction_check(None,i))
        response.autocomplete.assert_awaited_once_with([])

    async def test_report_only_public_exception(self):
        response=SimpleNamespace(is_done=lambda:False,send_message=AsyncMock(),autocomplete=AsyncMock())
        i=SimpleNamespace(guild=SimpleNamespace(owner_id=10),user=SimpleNamespace(id=20),type=discord.InteractionType.application_command,response=response,data={"name":"report_member","type":1})
        self.assertTrue(await OwnerCommandTree.interaction_check(None,i))
        i.data={"name":"security","type":1}
        self.assertFalse(await OwnerCommandTree.interaction_check(None,i))

    async def test_dm_appeal_exception(self):
        response=SimpleNamespace(is_done=lambda:False,send_message=AsyncMock(),autocomplete=AsyncMock())
        i=SimpleNamespace(guild=None,user=SimpleNamespace(id=20),type=discord.InteractionType.application_command,response=response,data={"name":"appeal","type":1})
        self.assertTrue(await OwnerCommandTree.interaction_check(None,i))
        i.data={"name":"report_member","type":1}
        self.assertFalse(await OwnerCommandTree.interaction_check(None,i))
