"""Owner-controlled security tools: bounded moderation, reports and safe recovery."""
import re
import time
import math
try:
    import resource
except ImportError:  # Windows local installations do not provide resource.
    resource=None
import unicodedata
from datetime import timedelta
import discord
from discord import app_commands
from discord.ext import commands
from community_tools import read_backup
from verification_gate import public_access

PROFILES={"relaxed":(10,5,5),"normal":(6,3,4),"strict":(5,3,3)}
def profile_limits(cfg):
    return PROFILES.get(cfg.get("security_profile","normal"),PROFILES["normal"])

def media_reason(message,q,now,limit):
    body=message.content
    custom=len(re.findall(r"<a?:[A-Za-z0-9_]+:\d+>",body))
    emoji=sum(0x1F300<=ord(c)<=0x1FAFF or 0x2600<=ord(c)<=0x27BF for c in body)
    files=len(getattr(message,"attachments",()))
    stickers=len(getattr(message,"stickers",()))
    gifs=bool(re.search(r"https?://(?:www\.)?(?:tenor\.com|giphy\.com|media\d*\.giphy\.com)/|https?://\S+\.gif(?:[?\s]|$)",body,re.I))
    if custom+emoji>=18 or files+stickers>=6: return True
    if not (files or stickers or gifs or custom+emoji>=4): return False
    while q and now-q[0][0]>10: q.popleft()
    if any(mid==message.id for _,mid in q): return False
    q.append((now,message.id))
    while len(q)>5: q.popleft()
    return len(q)>=limit

# Narrow opt-in phrase list; owner can extend it via /setup blocked_words.
def insult_reason(body):
    folded=unicodedata.normalize("NFKC",body).casefold()
    phrases=("fuck you","you are an idiot","va te faire foutre","sale idiot","sir t9wd","sir t9awed","سير تقود")
    if any(re.search(r"(?<!\w)"+re.escape(p)+r"(?!\w)",folded) for p in phrases):
        return "Insult filter"
    return None

def lockdown_active(bot,guild,cfg,member,channel):
    row=bot.store.one("SELECT expires FROM security_locks WHERE guild=? AND expires>?",(guild.id,time.time()))
    raid=cfg.get("raid_chat_lock") and bot.security.paused(guild.id)
    if not row and not raid: return False
    if member.bot or member.id==guild.owner_id or member.guild_permissions.administrator or member.guild_permissions.manage_messages:
        return False
    if not public_access(bot,guild,channel): return False
    if row: return True
    joined=getattr(member,"joined_at",None)
    return bool(joined and 0<=(discord.utils.utcnow()-joined).total_seconds()<300)

def explicit_mentions(message):
    visible=re.sub(r"\x60\x60\x60[\s\S]*?\x60\x60\x60|\x60[^\x60\n]*\x60","",message.content)
    ids={int(i) for i in re.findall(r"(?<!\\)<@!?(\d+)>",visible)}
    return (ids & set(message.raw_mentions))-{message.author.id}

async def ghost_alert(bot,before,after=None):
    guild=before.guild
    author=before.author
    if not guild or author.bot or author.id==guild.owner_id: return
    cfg=bot.store.config(guild.id)
    if not cfg["security_enabled"] or not cfg.get("anti_ghost",True): return
    if before.id in bot.automod.own_deletions: return
    if not public_access(bot,guild,before.channel): return
    old=explicit_mentions(before)
    new=explicit_mentions(after) if after is not None else set()
    if not old-new: return
    # Alert only: moderators can delete someone else's message; do not infer intent.
    key=(guild.id,"ghost",author.id)
    now=time.monotonic()
    if now-bot.security.alerted.get(key,float("-inf"))<60: return
    bot.security.alerted[key]=now
    await bot.security_alert(guild,"Possible ghost ping",f"Author ID {author.id} • channel ID {before.channel.id}. Mention disappeared after an edit or deletion. Review before sanctioning.")

def report_add(store,guild,reporter,target,reason,now=None):
    now=time.time() if now is None else now
    if reporter==target or not reason.strip(): raise ValueError("Choose another member and provide a reason.")
    with store.db:
        if store.db.execute("SELECT 1 FROM security_reports WHERE guild=? AND reporter=? AND created>?",(guild,reporter,now-300)).fetchone():
            raise ValueError("One report per five minutes.")
        return store.db.execute("INSERT INTO security_reports(guild,reporter,target,reason,created) VALUES(?,?,?,?,?)",(guild,reporter,target,reason,now)).lastrowid

def recovery_plan(store,guild,backup):
    data=read_backup(store,guild.id,backup)["structure"]
    if str(data.get("guild",{}).get("id"))!=str(guild.id): raise ValueError("Snapshot guild mismatch.")
    result=[]
    for kind,items in (("role",data.get("roles",[])),("channel",data.get("channels",[]))):
        for item in items:
            if kind=="role" and (item.get("managed") or item.get("is_everyone")): continue
            if kind=="channel" and item.get("type") not in ("category","text","voice"): continue
            old=int(item["id"])
            getter=guild.get_role if kind=="role" else guild.get_channel
            if getter(old): continue
            row=store.one("SELECT new_id FROM security_restored WHERE guild=? AND old_id=? AND kind=?",(guild.id,old,kind))
            if row and getter(row["new_id"]): continue
            # Skip same-name candidates rather than recreating ambiguous resources.
            existing=guild.roles if kind=="role" else guild.channels
            if any(r.name.casefold()==item["name"].casefold() for r in existing): continue
            result.append((kind,item))
    return sorted(result,key=lambda p:0 if p[0]=="role" else 1 if p[1].get("type")=="category" else 2)

async def recover_one(store,guild,kind,item):
    # Recreate only empty shells, without restoring elevated access or assignments.
    reason="TOV4R owner-confirmed recovery"
    if kind=="role":
        obj=await guild.create_role(name=item["name"],permissions=discord.Permissions.none(),mentionable=False,reason=reason)
    else:
        overwrites={guild.default_role:discord.PermissionOverwrite(view_channel=False),guild.me:discord.PermissionOverwrite(view_channel=True,manage_channels=True)}
        category=None
        if item.get("category_id"):
            old=int(item["category_id"])
            category=guild.get_channel(old)
            if category is None:
                row=store.one("SELECT new_id FROM security_restored WHERE guild=? AND old_id=? AND kind='channel'",(guild.id,old))
                if row: category=guild.get_channel(row["new_id"])
            if not isinstance(category,discord.CategoryChannel): category=None
        if item["type"]=="category": obj=await guild.create_category(item["name"],overwrites=overwrites,reason=reason)
        elif item["type"]=="voice": obj=await guild.create_voice_channel(item["name"],category=category,overwrites=overwrites,reason=reason)
        else: obj=await guild.create_text_channel(item["name"],category=category,overwrites=overwrites,reason=reason)
    store.run("INSERT OR REPLACE INTO security_restored VALUES(?,?,?,?)",(guild.id,int(item["id"]),obj.id,kind))
    return obj

async def answer(i,text,**kwargs):
    if i.response.is_done(): await i.followup.send(text,ephemeral=True,allowed_mentions=discord.AllowedMentions.none(),**kwargs)
    else: await i.response.send_message(text,ephemeral=True,allowed_mentions=discord.AllowedMentions.none(),**kwargs)

async def notify_warning_removed(bot,guild,user_id,count,case_id=None,recipient=None):
    """Send only after a real dismissal. DM failure never reverses moderation."""
    if count<=0: return False
    lang=bot.store.config(guild.id)["language"]
    case=f" (#{case_id})" if case_id is not None else ""
    if lang=="fr":
        body=f"✅ TOV4R • {guild.name}\n{count} avertissement(s) automatique(s) retiré(s){case}. Ils ne comptent plus dans les sanctions futures. Un timeout ou ban déjà appliqué reste inchangé."
    elif lang=="darija":
        body=f"✅ TOV4R • {guild.name}\nT7yed lik {count} warn automatique{case}. Ma b9ach kayt7seb f sanctions. Ila 3ndk mute wla ban déjà appliqué, ba9i kifma howa."
    else:
        body=f"✅ TOV4R • {guild.name}\n{count} automatic warning(s) removed{case}. They no longer count toward future sanctions. Existing timeouts or bans are unchanged."
    try:
        target=recipient or guild.get_member(user_id) or await bot.fetch_user(user_id)
        await target.send(body,allowed_mentions=discord.AllowedMentions.none())
        return True
    except discord.HTTPException:
        return False

def account_age_hours(member,now=None):
    now=discord.utils.utcnow() if now is None else now
    return max(0,(now-member.created_at).total_seconds()/3600)

def quarantine_matches(member,row,now=None):
    now=time.time() if now is None else now
    until=member.timed_out_until
    return bool(row and row["expires"]>now and until and abs(until.timestamp()-row["expires"])<1)

def quarantine_allowed(guild,member):
    return bool(guild.me and not member.bot and member.id!=guild.owner_id
        and not member.guild_permissions.administrator and guild.me.guild_permissions.moderate_members
        and guild.me.top_role>member.top_role)

def health_data(bot):
    ready=bot.is_ready()
    latency=bot.latency
    return {"online":ready,"gateway_latency_ms":round(latency*1000) if ready and math.isfinite(latency) else None,
            "uptime_seconds":int(time.monotonic()-getattr(bot,"process_started",time.monotonic())),
            "peak_ram_mb":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1) if resource else None}

def security_score(store,guild,now=None):
    """Configuration checklist only, not a penetration test or guarantee."""
    now=time.time() if now is None else now
    cfg=store.config(guild.id)
    p=guild.me.guild_permissions if guild.me else discord.Permissions.none()
    enabled=cfg["security_enabled"]
    last=store.one("SELECT MAX(created) AS at FROM community_backups WHERE guild=?",(guild.id,))
    checks=[
        ("Security enabled",20,enabled),
        ("Anti-spam and media",15,cfg["antispam"] and cfg["anti_media"] and enabled),
        ("Anti-scam",10,enabled and cfg["anti_scam"]),
        ("Audit log access",10,p.view_audit_log),
        ("Manage Messages",10,p.manage_messages),
        ("Moderate Members",10,p.moderate_members),
        ("Anti-nuke containment ready",10,enabled and cfg["anti_nuke_enforce"] and p.manage_roles and p.view_audit_log),
        ("Backup within 48h",10,last["at"] is not None and 0<=now-last["at"]<=172800),
        ("Recent account and voice alerts",5,enabled and cfg["anti_alt"] and cfg["anti_voice_spam"]),
    ]
    return {"score":sum(weight for _,weight,ok in checks if ok),"checks":[{"name":name,"weight":weight,"ok":bool(ok)} for name,weight,ok in checks]}

def add_appeal(store,guild,user,case_id,reason,now=None):
    now=time.time() if now is None else now
    if not reason.strip(): raise ValueError("Provide a reason.")
    with store.db:
        case=store.db.execute("SELECT id FROM automod_incidents WHERE guild=? AND user=? AND id=? AND dismissed=0 AND at>?",(guild,user,case_id,now-30*86400)).fetchone()
        if not case: raise ValueError("No matching active case for your account.")
        if store.db.execute("SELECT 1 FROM security_appeals WHERE guild=? AND user=? AND case_id=?",(guild,user,case_id)).fetchone():
            raise ValueError("An appeal for this case already exists.")
        if store.db.execute("SELECT 1 FROM security_appeals WHERE guild=? AND user=? AND created>?",(guild,user,now-300)).fetchone():
            raise ValueError("One appeal per five minutes.")
        return store.db.execute("INSERT INTO security_appeals(guild,user,case_id,reason,created) VALUES(?,?,?,?,?)",(guild,user,case_id,reason,now)).lastrowid

def owner(i): return i.guild is not None and i.user.id==i.guild.owner_id

class SecurityPlus(commands.Cog):
    security=app_commands.Group(name="security",description="Owner security dashboard and recovery tools",guild_only=True)
    def __init__(self,bot): self.bot=bot

    @commands.Cog.listener()
    async def on_member_join(self,member):
        guild=member.guild
        if member.bot or member.id==guild.owner_id: return
        cfg=self.bot.store.config(guild.id)
        if not cfg["security_enabled"] or not cfg["anti_alt"]: return
        age=account_age_hours(member)
        if age>=cfg["alt_age_hours"]: return
        # A recently created account is not proof of an alternate account.
        key=(guild.id,"recent_account",member.id)
        now=time.monotonic()
        if now-self.bot.security.alerted.get(key,float("-inf"))<60: return
        self.bot.security.alerted[key]=now
        await self.bot.security_alert(guild,"Recent account",f"Member ID {member.id} • account age {age:.1f} hours. Manual review only; account age alone is not evidence of an alt.")

    @commands.Cog.listener()
    async def on_voice_state_update(self,member,before,after):
        guild=member.guild
        if member.bot or member.id==guild.owner_id: return
        cfg=self.bot.store.config(guild.id)
        if not cfg["security_enabled"] or not cfg["anti_voice_spam"]: return
        old=before.channel.id if before.channel else None
        new=after.channel.id if after.channel else None
        if self.bot.security.observe_voice(guild.id,member.id,old,new):
            await self.bot.security_alert(guild,"Possible voice spam",f"Member ID {member.id} • repeated voice connects/disconnects. Check connection problems before sanctioning.")

    @app_commands.guild_only()
    @app_commands.command(name="health",description="Owner: view bot connection, uptime and peak memory")
    async def health(self,i:discord.Interaction):
        if not owner(i): return await answer(i,"Server owner only.")
        h=health_data(self.bot)
        await answer(i,f"Gateway: {'connected' if h['online'] else 'not ready'}\nLatency: {h['gateway_latency_ms']} ms\nUptime: {h['uptime_seconds']} seconds\nPeak RAM: {h['peak_ram_mb']} MB")

    @security.command(name="score",description="Review a configuration checklist scored out of 100")
    async def score(self,i:discord.Interaction):
        if not owner(i): return await answer(i,"Server owner only.")
        data=security_score(self.bot.store,i.guild)
        await answer(i,f"Security configuration score: {data['score']}/100\n"+"\n".join(f"{'✅' if c['ok'] else '⚠️'} {c['name']} ({c['weight']})" for c in data["checks"])+"\nChecklist only; not a guarantee of security.")

    @app_commands.command(name="appeal",description="Privately appeal your own automatic moderation case")
    async def appeal(self,i:discord.Interaction,case_id:app_commands.Range[int,1,2147483647],reason:app_commands.Range[str,5,500],server_id:str|None=None):
        if i.user.bot: return await answer(i,"Human users only.")
        if i.guild:
            gid=i.guild.id
        elif server_id and server_id.isascii() and server_id.isdecimal() and len(server_id)<=19 and int(server_id)<=9223372036854775807:
            gid=int(server_id)
        else: return await answer(i,"In DM, provide the server ID and your case ID.")
        if not self.bot.get_guild(gid): return await answer(i,"No matching active case for your account.")
        try: aid=add_appeal(self.bot.store,gid,i.user.id,case_id,reason)
        except ValueError as exc: return await answer(i,str(exc))
        await answer(i,f"Appeal #{aid} saved privately for owner review. No sanction changed.")

    @security.command(name="appeals",description="Owner: review appeals and record a decision privately")
    @app_commands.choices(decision=[app_commands.Choice(name=x,value=x) for x in ("accepted","rejected")])
    async def appeals(self,i:discord.Interaction,appeal_id:int|None=None,decision:app_commands.Choice[str]|None=None):
        if not owner(i): return await answer(i,"Server owner only.")
        if appeal_id is None:
            rows=self.bot.store.all("SELECT id,case_id,user FROM security_appeals WHERE guild=? AND decision='pending' ORDER BY id DESC LIMIT 20",(i.guild_id,))
            return await answer(i,"\n".join(f"#{r['id']} • case {r['case_id']} • user {r['user']}" for r in rows) or "No pending appeals.")
        row=self.bot.store.one("SELECT * FROM security_appeals WHERE guild=? AND id=?",(i.guild_id,appeal_id))
        if not row: return await answer(i,"Appeal not found.")
        if not decision: return await answer(i,f"Appeal #{appeal_id} • case {row['case_id']} • {row['decision']}\n{discord.utils.escape_markdown(row['reason'])}")
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("automod",i.guild_id,row["user"])]:
            with self.bot.store.db:
                n=self.bot.store.db.execute("UPDATE security_appeals SET decision=? WHERE guild=? AND id=? AND decision='pending'",(decision.value,i.guild_id,appeal_id)).rowcount
                if n and decision.value=="accepted":
                    self.bot.store.db.execute("UPDATE automod_incidents SET dismissed=1 WHERE guild=? AND id=? AND user=?",(i.guild_id,row["case_id"],row["user"]))
        if not n: return await answer(i,"Appeal already decided.")
        try:
            target=i.guild.get_member(row["user"]) or await self.bot.fetch_user(row["user"])
            await target.send(f"TOV4R • {i.guild.name}: appeal #{appeal_id} {decision.value}. Accepted appeals dismiss the warning; existing bans/timeouts are not automatically reversed.",allowed_mentions=discord.AllowedMentions.none())
            status="Member notified."
        except discord.HTTPException: status="Private notification unavailable."
        await answer(i,f"Appeal {decision.value}. {status} Existing sanctions unchanged.")

    @security.command(name="verification",description="Owner: check verification and optionally refresh only its existing panel")
    async def verification(self,i:discord.Interaction,refresh:bool=False):
        if not owner(i): return await answer(i,"Server owner only.")
        from verification_gate import active,access_role,access_problem,tracked as gate_tracked
        from community_premium import basic_role,VerifyView,language,paused
        from unified_setup import tracked,remember
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("setup",i.guild_id)]:
            guild=i.guild
            role=guild.get_role(tracked(self.bot,guild,"role","__verification__"))
            channel_id=gate_tracked(self.bot,guild.id,"verification_channel") or tracked(self.bot,guild,"channel:verification")
            channel=guild.get_channel(channel_id)
            gate=active(self.bot,guild.id)
            issues=[]
            if not basic_role(self.bot,guild,role,verification=True):
                issues.append("TOV4R Verified is missing, unsafe or above the bot role. Check its permissions and Manage Roles.")
            if gate:
                problem=access_problem(self.bot,guild,access_role(self.bot,guild))
                if problem: issues.append(problem)
            if paused(self.bot,guild.id): issues.append("Anti-raid verification pause is active.")
            if not isinstance(channel,discord.TextChannel) or not guild.me:
                issues.append("Tracked verification channel or bot membership missing.")
            else:
                p=channel.permissions_for(guild.me)
                if not (p.view_channel and p.send_messages and p.embed_links and p.read_message_history):
                    issues.append("Bot lacks View Channel, Send Messages, Embed Links or Read Message History in verification channel.")
                entry=channel.permissions_for(guild.default_role)
                if not (entry.view_channel and entry.read_message_history):
                    issues.append("Unverified members cannot view or read the verification channel.")
            if issues:
                return await answer(i,"Verification checks:\n"+"\n".join("⚠️ "+x for x in issues)+"\nNo roles or permissions changed.")
            if not refresh:
                return await answer(i,"✅ Role and channel checks passed. Gate: "+("active" if gate else "acknowledgement only")+". Use refresh:True to repair the button if needed.")
            try:
                msg=None
                mid=tracked(self.bot,guild,"panel:verification")
                if mid:
                    try: msg=await channel.fetch_message(mid)
                    except discord.NotFound: pass
                if msg is None:
                    async for candidate in channel.history(limit=50):
                        if candidate.author.id==self.bot.user.id and any(getattr(child,"custom_id",None)=="community:verify:v9" for row in candidate.components for child in row.children):
                            msg=candidate
                            break
                t=language(self.bot,guild.id)
                e=discord.Embed(title="TOV4R • "+t[2],description=t[3],colour=0x2ecc71)
                view=VerifyView(self.bot,t[2])
                if msg is not None:
                    if msg.author.id!=self.bot.user.id:
                        return await answer(i,"Tracked message is not owned by this bot. No changes.")
                    await msg.edit(embed=e,view=view)
                else:
                    msg=await channel.send(embed=e,view=view)
                remember(self.bot,guild,"panel:verification",msg.id,"message")
                self.bot.add_view(view,message_id=msg.id)
            except discord.HTTPException:
                return await answer(i,"Discord rejected the panel refresh. Check channel permissions.")
            await answer(i,"✅ Verification panel refreshed. No roles or channel permissions changed.")

    @security.command(name="panel",description="Show security settings privately")
    async def panel(self,i:discord.Interaction):
        if not owner(i): return await answer(i,"Server owner only.")
        cfg=self.bot.store.config(i.guild_id)
        now=time.time()
        rows=self.bot.store.one("SELECT COUNT(*) AS n FROM security_reports WHERE guild=? AND closed=0",(i.guild_id,))
        lock=self.bot.store.one("SELECT expires FROM security_locks WHERE guild=? AND expires>?",(i.guild_id,now))
        e=discord.Embed(title="TOV4R • Security dashboard",description=f"Profile: **{cfg['security_profile']}**\nMonitoring: {cfg['security_enabled']}\nLockdown: "+(f"<t:{int(lock['expires'])}:R>" if lock else "off"),color=0xef3340)
        for k in ("antispam","anti_ghost","anti_media","anti_scam","anti_insults","raid_chat_lock","anti_nuke_enforce","ban_after_3","anti_alt","anti_voice_spam"):
            e.add_field(name=k,value="ON" if cfg[k] else "OFF")
        e.add_field(name="Open reports",value=str(rows["n"]))
        e.add_field(name="Recent account threshold",value=f"{cfg['alt_age_hours']} hours")
        quarantines=self.bot.store.one("SELECT COUNT(*) AS n FROM security_quarantine WHERE guild=? AND expires>?",(i.guild_id,now))
        e.add_field(name="Active quarantine records",value=str(quarantines["n"]))
        await answer(i,"Use /security configure to change options.",embed=e)
    @security.command(name="configure",description="Choose profile and individual protections")
    @app_commands.choices(profile=[app_commands.Choice(name=p,value=p) for p in PROFILES])
    async def configure(self,i:discord.Interaction,profile:app_commands.Choice[str]|None=None,ghost:bool|None=None,media:bool|None=None,scam:bool|None=None,insults:bool|None=None,raid_lock:bool|None=None,alt:bool|None=None,alt_hours:app_commands.Range[int,1,168]|None=None,voice_spam:bool|None=None):
        if not owner(i): return await answer(i,"Server owner only.")
        changes={k:v for k,v in (("security_profile",profile.value if profile else None),("anti_ghost",ghost),("anti_media",media),("anti_scam",scam),("anti_insults",insults),("raid_chat_lock",raid_lock),("anti_alt",alt),("alt_age_hours",alt_hours),("anti_voice_spam",voice_spam)) if v is not None}
        self.bot.store.update(i.guild_id,changes)
        await answer(i,"Saved. /security panel shows current settings. Monitoring must already be enabled.")
    @security.command(name="lockdown",description="Temporarily restrict public chat without changing permissions")
    async def lockdown(self,i:discord.Interaction,minutes:app_commands.Range[int,0,30],confirm:bool=False):
        if not owner(i): return await answer(i,"Server owner only.")
        if not confirm: return await answer(i,"This temporarily removes new public-chat messages from non-staff members. No strikes. 0 ends it. Use confirm:True.")
        if not minutes:
            self.bot.store.run("DELETE FROM security_locks WHERE guild=?",(i.guild_id,))
            return await answer(i,"Manual lockdown ended.")
        if not self.bot.store.config(i.guild_id)["security_enabled"] or not i.guild.me or not i.guild.me.guild_permissions.manage_messages:
            return await answer(i,"Enable security and give bot Manage Messages first.")
        expires=time.time()+minutes*60
        self.bot.store.run("INSERT OR REPLACE INTO security_locks VALUES(?,?)",(i.guild_id,expires))
        await answer(i,f"Public-chat restriction ends <t:{int(expires)}:R>. No permissions changed.")
    @security.command(name="warn_reset",description="Dismiss automatic warnings for a member; does not reverse sanctions")
    async def warn_reset(self,i:discord.Interaction,member:discord.User,confirm:bool=False):
        if not owner(i): return await answer(i,"Server owner only.")
        if not confirm: return await answer(i,"Use confirm:True. Manual warnings and active timeouts are unchanged.")
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("automod",i.guild_id,member.id)]:
            n=self.bot.store.run("UPDATE automod_incidents SET dismissed=1 WHERE guild=? AND user=? AND dismissed=0",(i.guild_id,member.id)).rowcount
        if not n: return await answer(i,"No active automatic cases to dismiss.")
        delivered=await notify_warning_removed(self.bot,i.guild,member.id,n,recipient=member)
        status="Member notified privately." if delivered else "Warnings removed, but private notification unavailable."
        await answer(i,f"Dismissed {n} automatic cases. {status} Use /untimeout or /unban separately if needed.")
    @security.command(name="quarantine",description="Owner: temporarily restrict a member using a Discord timeout")
    async def quarantine(self,i:discord.Interaction,member:discord.Member,minutes:app_commands.Range[int,1,10080],reason:app_commands.Range[str,1,300],confirm:bool=False):
        if not owner(i): return await answer(i,"Server owner only.")
        if not reason.strip(): return await answer(i,"A moderation reason is required.")
        if not confirm: return await answer(i,f"Preview: restrict chat and voice participation for {minutes} minutes. No role changes or warning strikes. Set confirm:True to apply.")
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("automod",i.guild_id,member.id)]:
            try:
                live=await i.guild.fetch_member(member.id)
                if not quarantine_allowed(i.guild,live): return await answer(i,"Cannot quarantine this member: permissions, role hierarchy, owner, bot or Administrator.")
                if live.is_timed_out(): return await answer(i,"Member already has a timeout. Existing sanction left unchanged.")
                until=discord.utils.utcnow()+timedelta(minutes=minutes)
                await live.timeout(until,reason=f"TOV4R quarantine: {reason}")
                self.bot.store.run("INSERT OR REPLACE INTO security_quarantine VALUES(?,?,?,?,?)",(i.guild_id,live.id,until.timestamp(),i.user.id,reason))
            except discord.HTTPException:
                return await answer(i,"Quarantine failed; no record created.")
        self.bot.store.event(i.guild_id,"Security quarantine",f"Member ID {member.id} • expires {int(until.timestamp())}")
        try:
            await live.send(f"TOV4R • {i.guild.name}: temporary quarantine until <t:{int(until.timestamp())}:F>. Reason: {reason}. Contact the server owner to appeal.",allowed_mentions=discord.AllowedMentions.none())
            status="Member notified privately."
        except discord.HTTPException: status="Private notification unavailable."
        await answer(i,f"Quarantine applied until <t:{int(until.timestamp())}:F>. {status}")

    @security.command(name="quarantine_release",description="Owner: release a quarantine without clearing unrelated timeouts")
    async def quarantine_release(self,i:discord.Interaction,member:discord.Member):
        if not owner(i): return await answer(i,"Server owner only.")
        await i.response.defer(ephemeral=True)
        async with self.bot.locks[("automod",i.guild_id,member.id)]:
            row=self.bot.store.one("SELECT * FROM security_quarantine WHERE guild=? AND user=?",(i.guild_id,member.id))
            if not row: return await answer(i,"No quarantine record.")
            try:
                live=await i.guild.fetch_member(member.id)
                if not quarantine_matches(live,row):
                    self.bot.store.run("DELETE FROM security_quarantine WHERE guild=? AND user=?",(i.guild_id,member.id))
                    return await answer(i,"Quarantine expired or timeout changed. Other sanctions left unchanged.")
                if not quarantine_allowed(i.guild,live): return await answer(i,"Cannot release with current permissions.")
                await live.timeout(None,reason="TOV4R quarantine released by owner")
            except discord.HTTPException:
                return await answer(i,"Release failed; existing record retained.")
            self.bot.store.run("DELETE FROM security_quarantine WHERE guild=? AND user=?",(i.guild_id,member.id))
        self.bot.store.event(i.guild_id,"Security quarantine released",f"Member ID {member.id}")
        try:
            await live.send(f"✅ TOV4R • {i.guild.name}: your temporary quarantine has been removed.",allowed_mentions=discord.AllowedMentions.none())
            status="Member notified privately."
        except discord.HTTPException: status="Private notification unavailable."
        await answer(i,"Quarantine released. "+status)

    @security.command(name="quarantine_list",description="Owner: list current quarantine records")
    async def quarantine_list(self,i:discord.Interaction):
        if not owner(i): return await answer(i,"Server owner only.")
        rows=self.bot.store.all("SELECT user,expires FROM security_quarantine WHERE guild=? AND expires>? ORDER BY expires LIMIT 20",(i.guild_id,time.time()))
        await answer(i,"\n".join(f"{r['user']} • <t:{int(r['expires'])}:R>" for r in rows) or "No active quarantine records.")

    @security.command(name="reports",description="Review private member reports")
    async def reports(self,i:discord.Interaction,report_id:int|None=None,close:bool=False):
        if not owner(i): return await answer(i,"Server owner only.")
        if report_id is not None:
            row=self.bot.store.one("SELECT * FROM security_reports WHERE guild=? AND id=?",(i.guild_id,report_id))
            if not row: return await answer(i,"Report not found.")
            if close: self.bot.store.run("UPDATE security_reports SET closed=1 WHERE guild=? AND id=?",(i.guild_id,report_id))
            return await answer(i,f"Report #{report_id} • reporter {row['reporter']} • target {row['target']}\n{discord.utils.escape_markdown(row['reason'])}\n"+("Closed" if close or row["closed"] else "Open"))
        rows=self.bot.store.all("SELECT id,target,created FROM security_reports WHERE guild=? AND closed=0 ORDER BY id DESC LIMIT 20",(i.guild_id,))
        await answer(i,"\n".join(f"#{r['id']} • target {r['target']} • <t:{int(r['created'])}:R>" for r in rows) or "No open reports.")
    @app_commands.guild_only()
    @app_commands.command(name="report_member",description="Send a private moderation report to the server owner")
    async def report_member(self,i:discord.Interaction,member:discord.Member,reason:app_commands.Range[str,5,500]):
        if not isinstance(i.user,discord.Member) or i.user.bot or member.bot: return await answer(i,"Human members only.")
        try: rid=report_add(self.bot.store,i.guild_id,i.user.id,member.id,reason)
        except ValueError as exc: return await answer(i,str(exc))
        # Stored for owner review; no public posts and no automatic sanctions.
        await answer(i,f"Report #{rid} saved privately for owner review.")
    @security.command(name="restore",description="Preview or recreate missing empty role and channel shells")
    async def restore(self,i:discord.Interaction,backup_id:app_commands.Range[int,1,2147483647],confirm:bool=False):
        if not owner(i): return await answer(i,"Server owner only.")
        async with self.bot.locks[("security_restore",i.guild_id)]:
            try: plan=recovery_plan(self.bot.store,i.guild,backup_id)
            except (ValueError,KeyError,TypeError): return await answer(i,"Invalid or incompatible backup.")
            if not confirm:
                names="\n".join(f"{kind}: {discord.utils.escape_markdown(item['name'])[:80]}" for kind,item in plan[:10])
                return await answer(i,f"{len(plan)} missing candidates. Up to 10 per confirmed run:\n{names or 'None'}\nRoles have no privileges; channels are private. No messages, assignments or permission restoration.")
            if not i.guild.me or not (i.guild.me.guild_permissions.manage_roles and i.guild.me.guild_permissions.manage_channels):
                return await answer(i,"Bot needs Manage Roles and Manage Channels.")
            await i.response.defer(ephemeral=True)
            done=0
            failed=0
            for kind,item in plan[:10]:
                if not owner(i): break
                try: await recover_one(self.bot.store,i.guild,kind,item); done+=1
                except discord.HTTPException: failed+=1
            await answer(i,f"Created {done} empty resources; {failed} failed. Review permissions manually. Run preview again before restoring more.")
