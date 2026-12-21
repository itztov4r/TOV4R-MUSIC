"""Bounded guild-scoped moderation; opt-in three-strike bans, no stored message content."""
import re
import unicodedata
from urllib.parse import urlsplit
import os
import time
import logging
from collections import defaultdict,deque
from datetime import timedelta
import discord
from discord import app_commands
from discord.ext import commands
from verification_gate import public_access
from audit_labels import username
from security_plus import profile_limits, media_reason, insult_reason, lockdown_active, notify_warning_removed

log=logging.getLogger("tov4r.automod")
WINDOW=86400
RETENTION=30*WINDOW
PING_WINDOW=60
PING_LIMIT=6
MENTION_LIMIT=12
FLOOD_LIMIT=6
REPEAT_LIMIT=3
SPAM_WINDOW=8
# Keep the more consequential immediate raid-ban policy at its existing thresholds.
RAID_FLOOD_LIMIT=8
RAID_REPEAT_LIMIT=4
SPAM_WARN_COOLDOWN=5
OTHER_WARN_COOLDOWN=30
SPAM_REASONS=('Message flood','Repeated messages','Mass mentions','Media spam')
INVITE=re.compile(r"(?:discord\.gg/|discord(?:app)?\.com/invite/)",re.I)
LINK=re.compile(r"(?:https?://|www\.)\S+",re.I)

def scam_link(text):
    """Match Discord lookalike domains and gift claims. Never visit user URLs."""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = re.sub(r"[\u200b-\u200f\ufeff]", "", normalized)
    lure = re.search(r"\b(?:free\s+nitro|nitro\s+(?:free|gift|giveaway)|claim\s+(?:your\s+)?nitro)\b|نيترو مجاني", normalized)
    for match in re.finditer(r"(?:https?://|www\.)[^\s<>]+", normalized):
        url = match.group().rstrip(").,!?]}")
        try:
            host = urlsplit(url if "://" in url else "https://" + url).hostname
            if not host:
                continue
            host = host.rstrip(".").encode("idna").decode("ascii")
        except (ValueError, UnicodeError):
            continue
        if any(host == root or host.endswith("." + root) for root in
               ("discord.com", "discord.gg", "discord.gift", "discordapp.com", "discordapp.net", "discordstatus.com")):
            continue
        brand = host.translate(str.maketrans({"0":"o","1":"i","l":"i"}))
        if (host.startswith(("discord.com.", "discord.gift.", "discord.gg."))
                or re.match(r"^(?:www\.)?(?:discord|discorci|disgord)[.-](?:gift|nitro|login|verify|promo|bonus|giveaway)", brand)
                or re.fullmatch(r"(?:www\.)?discord\.(?:com|gg|gift)", brand)
                or (lure and any(token in host for token in ("nitro", "gift", "discord", "claim", "bonus")))):
            return True
    return False


def content_reason(cfg,text,mentions=0,mass=False):
    words=[w.strip().casefold() for w in cfg["blocked_words"].split(",") if w.strip()]
    # Count repeated broadcast tokens within a single message too.
    # Ignore code examples and escaped tokens; non-pinging text only triggers
    # when the message consists of repeated broadcast tokens.
    if cfg["security_enabled"]:
        if mentions>=MENTION_LIMIT: return "Mass mentions"
        visible=re.sub(r"```[\s\S]*?```|`[^`\n]*`","",text)
        broadcast=re.compile(r"(?<!\\)(?<!\w)@(?:everyone|here)\b")
        if len(broadcast.findall(visible))>=PING_LIMIT:
            if mass or not broadcast.sub("",visible).strip():
                return "Mass mentions"
    folded=text.casefold()
    if any(re.search(r"(?<!\w)"+re.escape(w)+r"(?!\w)",folded) for w in words): return "Blocked word"
    if cfg["anti_invites"] and INVITE.search(text): return "Discord invite"
    if cfg["anti_links"] and LINK.search(text): return "External link"
    return None

def escalation(count):
    return 5 if count>=5 else 1 if count>=3 else 0

def incident(store,guild,user,channel,message,reason,now):
    """Count ongoing flood, repetition and mention spam faster; other filters stay at 30 seconds."""
    cooldown=SPAM_WARN_COOLDOWN if reason in SPAM_REASONS else OTHER_WARN_COOLDOWN
    with store.db:
        if store.db.execute("SELECT 1 FROM automod_incidents WHERE guild=? AND message=?",(guild,message)).fetchone(): return None
        if store.db.execute("SELECT 1 FROM automod_incidents WHERE guild=? AND user=? AND at>? LIMIT 1",(guild,user,now-cooldown)).fetchone(): return None
        cur=store.db.execute("INSERT INTO automod_incidents(guild,user,channel,message,reason,at,action) VALUES(?,?,?,?,?,?,'removed')",(guild,user,channel,message,reason,now))
        n=store.db.execute("SELECT COUNT(*) n FROM automod_incidents WHERE guild=? AND user=? AND at>? AND dismissed=0",(guild,user,now-WINDOW)).fetchone()["n"]
        return cur.lastrowid,n

def policy_count(store,guild,user,cfg,now):
    if not cfg.get("ban_after_3") or not cfg.get("automod_ban_start"): return 0
    start=max(now-WINDOW,cfg["automod_ban_start"]/1000)
    previous=store.one("SELECT MAX(at) AS at FROM automod_incidents WHERE guild=? AND user=? AND action='banned' AND at>=?",(guild,user,start))
    if previous and previous["at"] is not None: start=max(start,previous["at"])
    row=store.one("SELECT COUNT(*) AS n FROM automod_incidents WHERE guild=? AND user=? AND at>? AND dismissed=0",(guild,user,start))
    return row["n"]

def second_warning_pending(store,guild,user,event_at,now):
    """Do not count queued pre-timeout messages as a new post-timeout offense."""
    row=store.one("SELECT MAX(timeout_until) AS until FROM automod_incidents WHERE guild=? AND user=? AND dismissed=0 AND at>?",(guild,user,now-WINDOW))
    until=row["until"] or 0
    return until>0 and (now<until or event_at<until)

def blacklist_get(store,guild,user,now=None):
    now=time.time() if now is None else now
    return store.one("SELECT * FROM chat_blacklist WHERE guild=? AND user=? AND expires>?",(guild,user,now))

def blacklist_remove(store,guild,user):
    with store.db:
        store.db.execute("DELETE FROM chat_blacklist_messages WHERE guild=? AND user=?",(guild,user))
        return bool(store.db.execute("DELETE FROM chat_blacklist WHERE guild=? AND user=?",(guild,user)).rowcount)

def blacklist_set(store,guild,user,moderator,minutes,reason,now=None):
    now=time.time() if now is None else now
    if not 1<=minutes<=10080 or not reason.strip(): raise ValueError("Duration 1–10080 minutes and a reason required.")
    with store.db:
        store.db.execute("DELETE FROM chat_blacklist_messages WHERE guild=? AND user=?",(guild,user))
        store.db.execute("INSERT OR REPLACE INTO chat_blacklist(guild,user,moderator,reason,started,expires) VALUES(?,?,?,?,?,?)",(guild,user,moderator,reason,now,now+minutes*60))
    return now+minutes*60

def blacklist_warn(store,guild,user,message,now=None):
    now=time.time() if now is None else now
    with store.db:
        row=store.db.execute("SELECT warnings,last_notice,expires FROM chat_blacklist WHERE guild=? AND user=? AND expires>?",(guild,user,now)).fetchone()
        if not row: return None
        if not store.db.execute("INSERT OR IGNORE INTO chat_blacklist_messages(guild,user,message) VALUES(?,?,?)",(guild,user,message)).rowcount: return None
        notify=row["warnings"]==0 or now-row["last_notice"]>=60
        store.db.execute("UPDATE chat_blacklist SET warnings=warnings+1,last_notice=? WHERE guild=? AND user=?",(now if notify else row["last_notice"],guild,user))
        return row["warnings"]+1,notify,row["expires"]

def blacklist_prune(store,now=None):
    now=time.time() if now is None else now
    with store.db:
        store.db.execute("DELETE FROM chat_blacklist_messages WHERE EXISTS (SELECT 1 FROM chat_blacklist b WHERE b.guild=chat_blacklist_messages.guild AND b.user=chat_blacklist_messages.user AND b.expires<=?)",(now,))
        store.db.execute("DELETE FROM chat_blacklist WHERE expires<=?",(now,))

def protected(member):
    # All human members, including administrators and moderators, follow the
    # configured filters. Only the current guild owner is exempt.
    return member.bot or member.id==member.guild.owner_id

def warning_text(lang,server,reason,iid,count,ban_mode,action):
    if lang=="fr":
        return f"TOV4R • {server} — Avertissement {count}/3" + (f" (timeout au 2e, bannissement au 3e incident en 24 h)" if ban_mode else "") + f"\nMotif : {reason}. Cas #{iid}. {action}. Contactez le staff si c'est une erreur."
    if lang=="darija":
        return f"TOV4R • {server} — Warning {count}/3" + (" (warn 2 = mute 1 min; warn 3 = ban f 24h)" if ban_mode else "") + f"\nSabab: {reason}. Case #{iid}. {action}. Hder m3a staff ila kan ghalat."
    return f"TOV4R • {server} — Warning {count}/3" + (" (second incident = 1 min timeout; third in 24h = ban)" if ban_mode else "") + f"\nReason: {reason}. Case #{iid}. {action}. Contact staff if this was a mistake."

class RaidWatch:
    """Track only distinct arrivals in the detected wave and their own new messages."""
    def __init__(self):
        self.joins = {}
        self.watch = {}
        self.messages = {}
        self.wave_until = 0

    def prune(self, now):
        self.joins = {k:v for k,v in self.joins.items() if now-v <= 30}
        for user, (_, until) in list(self.watch.items()):
            if now > until:
                self.watch.pop(user)
                self.messages.pop(user, None)

    def join(self, user, joined, now):
        self.prune(now)
        self.joins[(user, joined)] = now
        if len({uid for uid, _ in self.joins}) >= 8:
            self.wave_until = now + 120
            for uid, arrival in self.joins:
                self.watch[uid] = (arrival, now + 120)
        elif now < self.wave_until:
            self.watch[user] = (joined, now + 120)

    def spam(self, user, joined, mid, content, now):
        current = self.watch.get(user)
        if not current or current[0] != joined or now > current[1]:
            return False
        q = self.messages.setdefault(user, deque(maxlen=RAID_FLOOD_LIMIT))
        while q and now-q[0][0] > SPAM_WINDOW:
            q.popleft()
        if any(m == mid for _, m, _ in q):
            return False
        normalized = " ".join(content.casefold().split())
        fp = hash(normalized) if len(normalized) >= 3 else None
        q.append((now, mid, fp))
        return len(q) >= RAID_FLOOD_LIMIT or (fp is not None and sum(x == fp for _, _, x in q) >= RAID_REPEAT_LIMIT)


class AutoMod:
    def __init__(self,bot):
        self.bot=bot
        self.samples=defaultdict(deque)
        self.pings=defaultdict(deque)
        self.media=defaultdict(deque)
        self.own_deletions={}
        self.raid_guild = int(os.getenv("GUARD_GUILD") or 0)
        self.raid = RaidWatch()
        bot.add_listener(self.raid_join, "on_member_join")
        bot.add_listener(self.raid_ready, "on_ready")

    async def raid_ready(self):
        guild = self.bot.get_guild(self.raid_guild)
        if guild and guild.me:
            log.info("Raid-wave policy monitoring=%s ban_members=%s", bool(self.bot.store.config(guild.id)["security_enabled"]), guild.me.guild_permissions.ban_members)

    async def raid_join(self, member):
        if member.guild.id == self.raid_guild and member.joined_at and not protected(member) and self.bot.store.config(member.guild.id)["security_enabled"]:
            self.raid.join(member.id, member.joined_at, time.monotonic())

    async def ban_raid_spammer(self, member):
        guild = member.guild
        async with self.bot.locks[("automod", guild.id, member.id)]:
            if member.id not in self.raid.watch:
                return True
            try:
                live = await guild.fetch_member(member.id)
                if (live.joined_at != member.joined_at or protected(live) or
                    not self.bot.store.config(guild.id)["security_enabled"]):
                    return False
                if not guild.me.guild_permissions.ban_members or live.top_role >= guild.me.top_role:
                    outcome = "البان تعذر بسبب الصلاحيات أو ترتيب الرولات"
                else:
                    await live.ban(reason="TOV4R: verified message spam by a raid-wave arrival", delete_message_seconds=0)
                    outcome = "تبان بسبب السبام فموجة الدخول"
            except discord.NotFound:
                return True
            except discord.HTTPException:
                outcome = "تعذر تنفيذ البان، راجع العضو"
            self.raid.watch.pop(member.id, None)
            self.raid.messages.pop(member.id, None)
            await self.bot.security_alert(guild, "Raid spam", f"@{member.name} · {outcome}")
            return outcome.startswith("تبان")
    def prune(self,now=None):
        now=time.monotonic() if now is None else now
        self.raid.prune(now)
        if getattr(self.bot,'store',None) is not None: blacklist_prune(self.bot.store)
        for k,q in list(self.samples.items()):
            if not q or now-q[-1][0]>30: self.samples.pop(k,None)
        for k,q in list(self.media.items()):
            if not q or now-q[-1][0]>30: self.media.pop(k,None)
        for mid,at in list(self.own_deletions.items()):
            if now-at>120: self.own_deletions.pop(mid,None)
        for k,q in list(self.pings.items()):
            if not q or now-q[-1][0]>PING_WINDOW: self.pings.pop(k,None)
    def reason(self,message,cfg,edited=False,now=None):
        now=time.monotonic() if now is None else now
        key=(message.guild.id,message.author.id)
        reason=content_reason(cfg,message.content,len(set(message.raw_mentions))+len(set(message.raw_role_mentions)),message.mention_everyone)
        if cfg["security_enabled"] and message.mention_everyone and not edited:
            # Also count distinct messages that trigger real broadcasts.
            # Edits do not count as additional broadcasts in this rolling window.
            p=self.pings[key]
            while p and now-p[0][0]>PING_WINDOW: p.popleft()
            if all(mid!=message.id for _,mid in p): p.append((now,message.id))
            while len(p)>PING_LIMIT: p.popleft()
            if len(p)>=PING_LIMIT: return "Mass mentions"
        if not reason and cfg["security_enabled"] and cfg.get("anti_insults",False):
            reason=insult_reason(message.content)
        if reason or edited or not cfg["antispam"]: return reason
        flood_limit,repeat_limit,media_limit=profile_limits(cfg)
        if cfg["security_enabled"] and cfg.get("anti_media",True):
            if media_reason(message,self.media[key],now,media_limit):
                return "Media spam"
        q=self.samples[key]
        # Compare in memory only, using process-local hashes; no stored content.
        normalized=unicodedata.normalize("NFKC",message.content).casefold()
        normalized=re.sub(r"[\u200b\u200e\u200f\ufeff]","",normalized)
        normalized=" ".join(normalized.split())
        fingerprint=hash(normalized) if len(normalized)>=3 else None
        while q and now-q[0][0]>SPAM_WINDOW: q.popleft()
        if any(mid==message.id for _,mid,_ in q): return None
        q.append((now,message.id,fingerprint))
        while len(q)>flood_limit: q.popleft()
        if len(q)>=flood_limit: return "Message flood"
        if fingerprint is not None and sum(h==fingerprint for _,_,h in q)>=repeat_limit: return "Repeated messages"
        return None
    async def second_warning_timeout(self,guild,member,iid):
        try:
            live=await guild.fetch_member(member.id)
            cfg=self.bot.store.config(guild.id)
            if not cfg["ban_after_3"] or policy_count(self.bot.store,guild.id,live.id,cfg,time.time())!=2 or protected(live):
                return "removed; warning recorded"
            me=guild.me
            if (not me or not me.guild_permissions.moderate_members or
                    live.guild_permissions.administrator or live.top_role>=me.top_role):
                return "removed; timeout unavailable (permissions or role hierarchy)"
            until=discord.utils.utcnow()+timedelta(minutes=1)
            existing=live.timed_out_until
            if existing and existing>=until:
                until=existing
            else:
                await live.timeout(until,reason=f"TOV4R AutoMod: second warning; case {iid}")
            self.bot.store.run("UPDATE automod_incidents SET timeout_until=? WHERE guild=? AND id=?",(until.timestamp(),guild.id,iid))
            key=(guild.id,live.id)
            self.samples.pop(key,None)
            self.pings.pop(key,None)
            self.media.pop(key,None)
            return "timeout 1 min (or existing longer timeout)"
        except discord.HTTPException:
            return "removed; timeout refused"

    async def handle_blacklist(self,message):
        guild=message.guild
        member=message.author
        if not blacklist_get(self.bot.store,guild.id,member.id): return False
        async with self.bot.locks[("automod",guild.id,member.id)]:
            if protected(member) or not blacklist_get(self.bot.store,guild.id,member.id): return False
            try:
                self.own_deletions[message.id]=time.monotonic()
                await message.delete()
            except discord.NotFound:
                return True
            except discord.HTTPException:
                # Do not record a warning for a message that could not be removed.
                return False
            result=blacklist_warn(self.bot.store,guild.id,member.id,message.id)
            if result and result[1]:
                count,_,expires=result
                try:
                    await member.send(f"TOV4R • {guild.name}: temporary chat restriction. Message removed; restriction warning #{count}. Ends <t:{int(expires)}:R>. Contact the server owner if this is an error.",allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException: pass
            return True

    async def handle(self,message,edited=False):
        member=message.author; guild=message.guild
        if protected(member): return False
        if await self.handle_blacklist(message): return True
        cfg=self.bot.store.config(guild.id)
        if cfg['security_enabled'] and lockdown_active(self.bot,guild,cfg,member,message.channel):
            try:
                self.own_deletions[message.id]=time.monotonic()
                await message.delete()
            except discord.HTTPException: pass
            return True
        if (not edited and guild.id == self.raid_guild and cfg["security_enabled"]
                and self.raid.spam(member.id, member.joined_at, message.id, message.content, time.monotonic())):
            if await self.ban_raid_spammer(member):
                return True
        if cfg['security_enabled'] and cfg.get('anti_scam',True) and scam_link(message.content):
            try:
                self.own_deletions[message.id]=time.monotonic()
                await message.delete()
                result = "تحيدات الرسالة"
            except discord.NotFound:
                return True
            except discord.HTTPException:
                result = "تعذّر الحذف، راجع القناة"
            key = (guild.id, "scam", member.id)
            if self.bot.security.alerted.get(key, float("-inf")) + 60 <= time.monotonic():
                self.bot.security.alerted[key] = time.monotonic()
                detail = f"@{discord.utils.escape_markdown(member.name)} · {message.channel.mention} · {result}"
                await self.bot.security_alert(guild, "Anti-Scam • رابط مشبوه", detail)
            return True
        reason=self.reason(message,cfg,edited)
        if not reason: return False
        async with self.bot.locks[("automod",guild.id,member.id)]:
            if protected(member): return False
            try:
                self.own_deletions[message.id]=time.monotonic()
                await message.delete()
            except discord.NotFound: return True
            except discord.HTTPException:
                return True  # No strike or timeout for an unsuccessful deletion.
            cfg=self.bot.store.config(guild.id)
            now=time.time()
            event_time=(message.edited_at if edited else message.created_at) or message.created_at
            if cfg["ban_after_3"] and second_warning_pending(self.bot.store,guild.id,member.id,event_time.timestamp(),now):
                return True
            record=incident(self.bot.store,guild.id,member.id,message.channel.id,message.id,reason,now)
            if record is None: return True
            iid,count=record
            cfg=self.bot.store.config(guild.id)
            strikes=policy_count(self.bot.store,guild.id,member.id,cfg,time.time())
            ban_mode=cfg["ban_after_3"]
            action="removed; warning recorded"
            if ban_mode and strikes==2:
                action=await self.second_warning_timeout(guild,member,iid)
            # Notify privately before any removal from the server. Never copy the message.
            try:
                if ban_mode:
                    notice=warning_text(cfg["language"],guild.name,reason,iid,min(strikes,3),True,action)
                else:
                    notice=f"TOV4R • {guild.name}: message removed ({reason}). Case #{iid}. Warning recorded. Contact staff if this was a mistake."
                await member.send(notice,allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException: pass
            # Recheck the policy and the live member before a consequential action.
            cfg=self.bot.store.config(guild.id)
            if cfg["ban_after_3"] and policy_count(self.bot.store,guild.id,member.id,cfg,time.time())>=3:
                try:
                    live=await guild.fetch_member(member.id)
                    current=self.bot.store.config(guild.id)
                    if current["ban_after_3"] and policy_count(self.bot.store,guild.id,member.id,current,time.time())>=3:
                        if not protected(live) and guild.me and guild.me.guild_permissions.ban_members and live.top_role<guild.me.top_role:
                            await live.ban(reason=f"TOV4R AutoMod: three strikes in 24h; case {iid}",delete_message_seconds=0)
                            action="banned"
                        else: action="removed; ban unavailable (permissions or protected member)"
                except discord.NotFound: action="removed; member no longer available"
                except discord.HTTPException: action="removed; ban refused"
            elif not cfg["ban_after_3"]:
                mins=escalation(count) if cfg["automod_progressive"] and reason in SPAM_REASONS else 0
                if mins and not protected(member) and not member.guild_permissions.administrator and guild.me and guild.me.guild_permissions.moderate_members and member.top_role<guild.me.top_role and not member.is_timed_out():
                    try:
                        await member.timeout(timedelta(minutes=mins),reason=f"TOV4R AutoMod case {iid}: {reason}")
                        action=f"timeout {mins} min"
                    except discord.HTTPException: action="removed; timeout refused"
            self.bot.store.run("UPDATE automod_incidents SET action=? WHERE guild=? AND id=?",(action,guild.id,iid))
            channel=guild.get_channel(cfg["security_channel"] or cfg["logs_channel"])
            if guild.me and isinstance(channel,discord.TextChannel) and not public_access(self.bot,guild,channel):
                # Require no explicit view grants except administrators, bot, or configured support.
                safe=True
                for target,ow in channel.overwrites.items():
                    if ow.view_channel is True and target.id!=guild.me.id:
                        if not isinstance(target,discord.Role) or not (target.permissions.administrator or target.id==cfg["support_role"]):
                            safe=False; break
                if safe:
                    try:
                        await channel.send(embed=discord.Embed(title=f"TOV4R • AutoMod #{iid}",description=f"Member: {username(member)}\nReason: {reason}\nRecent incidents: {count}\nPolicy strikes: {strikes}/3\nAction: {action}",colour=0xef3340),allowed_mentions=discord.AllowedMentions.none())
                    except discord.HTTPException: pass
            return True

async def reply(i,text):
    if i.response.is_done(): await i.followup.send(text,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    else: await i.response.send_message(text,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())

class AutoModCommands(commands.Cog):
    def __init__(self,bot): self.bot=bot
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.command(description="Review recent automatic moderation cases privately")
    async def mod_history(self,i:discord.Interaction,member:discord.Member|None=None):
        args=(i.guild_id,)
        sql="SELECT id,user,reason,at,action,dismissed FROM automod_incidents WHERE guild=?"
        if member: sql+=" AND user=?"; args+=(member.id,)
        rows=self.bot.store.all(sql+" ORDER BY id DESC LIMIT 10",args)
        lines=[f"#{r['id']} • {r['user']} • {r['reason']} • {r['action']}"+(" • dismissed" if r["dismissed"] else "") for r in rows]
        await reply(i,"\n".join(lines) or "No automatic moderation cases.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.command(description="Dismiss an incorrect AutoMod case from escalation")
    async def mod_dismiss(self,i:discord.Interaction,case_id:app_commands.Range[int,1,2147483647]):
        r=self.bot.store.one("SELECT user,dismissed FROM automod_incidents WHERE guild=? AND id=?",(i.guild_id,case_id))
        if not r: return await reply(i,"Case not found.")
        if r["dismissed"]: return await reply(i,"Case already dismissed.")
        target=i.guild.get_member(r["user"])
        if target and i.user.id!=i.guild.owner_id and target.top_role>=i.user.top_role: return await reply(i,"Cannot moderate this member.")
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("automod",i.guild_id,r["user"])]:
            n=self.bot.store.run("UPDATE automod_incidents SET dismissed=1 WHERE guild=? AND id=? AND dismissed=0",(i.guild_id,case_id)).rowcount
        if not n: return await reply(i,"Case already dismissed or no longer available.")
        delivered=await notify_warning_removed(self.bot,i.guild,r["user"],n,case_id=case_id,recipient=target)
        status="Member notified privately." if delivered else "Case dismissed, but private notification unavailable."
        await reply(i,status+" Existing sanctions are not reversed; use /untimeout or /unban if appropriate.")
    @app_commands.guild_only()
    @app_commands.command(description="Owner: temporarily restrict a member's chat and record separate warnings")
    async def blacklist_add(self,i:discord.Interaction,member:discord.Member,minutes:app_commands.Range[int,1,10080],reason:app_commands.Range[str,1,300]):
        if i.user.id!=i.guild.owner_id: return await reply(i,"Server owner only.")
        if protected(member): return await reply(i,"The server owner and bots are exempt.")
        if not reason.strip(): return await reply(i,"A moderation reason is required.")
        if not i.guild.me or not i.guild.me.guild_permissions.manage_messages:
            return await reply(i,"Bot needs Manage Messages.")
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("automod",i.guild_id,member.id)]:
            expires=blacklist_set(self.bot.store,i.guild_id,member.id,i.user.id,minutes,reason)
        try:
            await member.send(f"TOV4R • {i.guild.name}: temporary chat restriction until <t:{int(expires)}:F>. Reason: {reason}. Messages will be removed and counted separately; no automatic ban for the restriction. Contact the server owner to appeal.",allowed_mentions=discord.AllowedMentions.none())
            delivery="Member notified privately."
        except discord.HTTPException:
            delivery="Private notification unavailable."
        await reply(i,f"Chat restriction enabled for user {member.id} until <t:{int(expires)}:F>. {delivery}")

    @app_commands.guild_only()
    @app_commands.command(description="Owner: end a member's temporary chat restriction")
    async def blacklist_remove(self,i:discord.Interaction,member:discord.User):
        if i.user.id!=i.guild.owner_id: return await reply(i,"Server owner only.")
        async with self.bot.locks[("automod",i.guild_id,member.id)]:
            removed=blacklist_remove(self.bot.store,i.guild_id,member.id)
        await reply(i,"Chat restriction removed." if removed else "No restriction for this user.")

    @app_commands.guild_only()
    @app_commands.command(description="Owner: privately list active chat restrictions")
    async def blacklist_list(self,i:discord.Interaction):
        if i.user.id!=i.guild.owner_id: return await reply(i,"Server owner only.")
        rows=self.bot.store.all("SELECT user,expires,warnings FROM chat_blacklist WHERE guild=? AND expires>? ORDER BY expires LIMIT 20",(i.guild_id,time.time()))
        await reply(i,"\n".join(f"{r['user']} • ends <t:{int(r['expires'])}:R> • {r['warnings']} warnings" for r in rows) or "No active chat restrictions.")

    async def cog_app_command_error(self,i,error):
        await reply(i,"Moderation permission required or action unavailable.")

