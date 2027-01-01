"""Readable, non-pinging labels and staff-only ticket audit destinations."""
import discord
from verification_gate import public_access

def username(user):
    name = getattr(user, 'name', None)
    if not name:
        return 'Unknown user'
    return '@' + discord.utils.escape_markdown(discord.utils.escape_mentions(name))

def channel_name(channel):
    name = getattr(channel, 'name', None)
    return '#' + discord.utils.escape_markdown(discord.utils.escape_mentions(name)) if name else 'Unknown channel'

def private_ticket_logs(bot, guild, channel):
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        return False
    if public_access(bot, guild, channel) or not guild.me:
        return False
    if channel.overwrites_for(guild.default_role).view_channel is not False:
        return False
    cfg = bot.store.config(guild.id)
    if channel.id in (cfg['logs_channel'], cfg['security_channel']):
        return False
    if bot.store.one('SELECT channel FROM tickets WHERE guild=? AND channel=?', (guild.id, channel.id)):
        return False
    privileged = ('administrator', 'manage_guild', 'moderate_members', 'view_audit_log', 'manage_messages')
    def staff_role(role):
        return role.id == cfg['support_role'] or (role.managed and role in guild.me.roles) or any(
            getattr(role.permissions, p, False) for p in privileged)
    for role in guild.roles:
        if channel.permissions_for(role).view_channel and not staff_role(role):
            return False
    for target, overwrite in channel.overwrites.items():
        if overwrite.view_channel is True:
            if isinstance(target, discord.Role):
                if not staff_role(target):
                    return False
            elif target.id not in (guild.me.id, guild.owner_id):
                # Do not silently include individual non-owner accounts.
                return False
    p = channel.permissions_for(guild.me)
    return p.view_channel and p.send_messages and p.embed_links
