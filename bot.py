import os
import json
import re
import hashlib
import time
import hmac
from aiohttp import web
import logging
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv
load_dotenv()
import state

scope = discord.Object(id=state.guild_id)
intents = discord.Intents.none()
intents.guilds = intents.guild_messages = True
intents.members = os.getenv("MEMBER_EVENTS", "0") == "1"
intents.voice_states = intents.moderation = True

class Monitor(discord.Client):
    async def setup_hook(self):
        global scope
        if not state.guild_id:
            servers = [g async for g in self.fetch_guilds(limit=2)]
            if len(servers) != 1:
                raise RuntimeError("Set GUILD_ID: bot belongs to zero or multiple servers")
            commands = tree.get_commands(guild=scope)
            scope = discord.Object(id=servers[0].id)
            state.open_store(scope.id)
            for cmd in commands:
                tree.add_command(cmd, guild=scope)
        await tree.sync()  # Remove legacy global music commands for this application.
        secret = os.getenv("GUARD_SECRET")
        if secret:
            app = web.Application(client_max_size=4096)
            async def receive(request):
                if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), ("Bearer " + secret).encode()):
                    raise web.HTTPForbidden()
                packet = await request.json()
                if not isinstance(packet, dict) or packet.get("guild") != scope.id:
                    raise web.HTTPBadRequest()
                if packet.get("kind") == "heartbeat":
                    self.guard_peer = time.monotonic()
                elif isinstance(packet.get("alert"), str) and packet["alert"]:
                    state.log("guard", "🚨 Tov4r Bot · " + packet["alert"][:190])
                else:
                    raise web.HTTPBadRequest()
                return web.Response(text="ack")
            app.router.add_post("/guard", receive)
            self.guard_runner = web.AppRunner(app, access_log=None)
            await self.guard_runner.setup()
            await web.TCPSite(self.guard_runner, "::", int(os.getenv("GUARD_PORT", "8571"))).start()
        worker.start()
        report.start()
        community_news.start()

client = Monitor(intents=intents, allowed_mentions=discord.AllowedMentions.none())
tree = app_commands.CommandTree(client)

def record(guild, kind, detail):
    if guild and guild.id == scope.id:
        state.log(kind, detail[:850])

@client.event
async def on_ready():
    print(f"Discord connected. Application ID {client.application_id}", flush=True)
    guild = client.get_guild(scope.id)
    if guild is None:
        logging.warning("Waiting for installation in configured guild")
    else:
        await configure_guild(guild)

@client.event
async def on_guild_join(guild):
    await configure_guild(guild)

async def configure_guild(guild):
    if guild.id != scope.id:
        return
    try:
        await tree.sync(guild=scope)
    except discord.Forbidden:
        logging.warning("Command registration denied for configured guild")
        return
    print("Monitor online in configured guild", flush=True)
    if guild.me.nick != "tov4r":
        try:
            await guild.me.edit(nick="tov4r")
        except discord.HTTPException:
            logging.warning("Could not set server nickname")

@client.event
async def on_message(message):
    if not message.author.bot:
        if message.guild and news_source(message.channel):
            news_counts["chat"] += 1
        record(message.guild, "message", f"💬 @{clean(message.author.name)} كتب ميساج فـ <#{message.channel.id}>")

@client.event
async def on_member_join(member):
    record(member.guild, "join", f"📥 {member} دخل للسيرفر")

@client.event
async def on_member_remove(member):
    record(member.guild, "leave", f"📤 {member} خرج من السيرفر")

@client.event
async def on_voice_state_update(member, before, after):
    if member.bot or before.channel == after.channel:
        return
    if news_source(after.channel):
        news_counts["voice"] += 1
    user = "@" + clean(member.name)
    if not before.channel:
        detail = f"🟢 **دخل للفوكال**\nالعضو {user}\nالروم {clean(after.channel.name)}"
    elif not after.channel:
        detail = f"🔴 **خرج من الفوكال**\nالعضو {user}\nالروم {clean(before.channel.name)}"
    else:
        detail = f"🔄 **بدّل الفوكال**\nالعضو {user}\nمن {clean(before.channel.name)}\nلـ {clean(after.channel.name)}"
    record(member.guild, "voice_join" if after.channel else "voice_leave", detail)

async def audit_username(guild, user, user_id):
    if user_id is None:
        return "مستخدم غير معروف"
    if not getattr(user, "name", None):
        user = guild.get_member(user_id) or client.get_user(user_id)
    if user is None:
        try:
            user = await client.fetch_user(user_id)
        except discord.HTTPException:
            return "مستخدم غير معروف"
    return "@" + discord.utils.escape_markdown(user.name)


def clean(value):
    return discord.utils.escape_markdown(" ".join(str(value).split())[:100])

def shown(value):
    if value is None:
        return "بلا قيمة"
    if isinstance(value, bool):
        return "مفعّل" if value else "مطفي"
    return clean(getattr(value, "name", value))

def audit_detail(entry, actor, label, subject):
    action = entry.action.name
    before, after = entry.before, entry.after
    if action in ("member_move", "member_disconnect"):
        count = getattr(entry.extra, "count", None)
        who = "عضو واحد" if count == 1 else f"{count} أعضاء" if count else "عدد غير محدد"
        if action == "member_disconnect":
            return f"**إخراج من الفوكال**\nالمنفّذ {actor}\nخرج {who} · Discord ما عطاش الأسماء"
        channel = getattr(entry.extra, "channel", None)
        dest = getattr(channel, "name", None)
        return f"**نقل {who}**\nالمنفّذ {actor}" + (f"\nللروم {clean(dest)}" if dest else "")
    if action in ("channel_create", "channel_delete", "role_create", "role_delete"):
        title = {"channel_create": "إنشاء قناة", "channel_delete": "حذف قناة",
                 "role_create": "إنشاء رول", "role_delete": "حذف رول"}[action]
        return f"**{title}**\nالمنفّذ {actor}\nالاسم {label}"
    parts = []
    if action == "member_role_update":
        for side, verb in ((after, "زاد"), (before, "حيّد")):
            roles = getattr(side, "roles", [])
            if roles:
                parts.append(verb + " رول " + "، ".join(clean(getattr(r, "name", None) or "باسم غير متاح") for r in roles))
        return "**" + ("، ".join(parts) or "تغيير الرولات") + f"**\nالمنفّذ {actor}\nالعضو {label}"
    if action.startswith("overwrite_"):
        title = {"overwrite_create":"زاد استثناء ديال الصلاحيات", "overwrite_update":"بدّل استثناء ديال الصلاحيات", "overwrite_delete":"حيّد استثناء ديال الصلاحيات"}[action]
        def flags(side, name):
            return {k for k, enabled in (getattr(side, name, None) or []) if enabled}
        old_allow, old_deny = flags(before, "allow"), flags(before, "deny")
        new_allow, new_deny = flags(after, "allow"), flags(after, "deny")
        for perm in sorted(old_allow | old_deny | new_allow | new_deny):
            old = "سماح" if perm in old_allow else "منع" if perm in old_deny else "موروث"
            new = "سماح" if perm in new_allow else "منع" if perm in new_deny else "موروث"
            if old != new:
                parts.append(f"{perm} ({old} → {new})")
        return f"**{title}**\nالمنفّذ {actor}\nالقناة {label}\nالعضو أو الرول {subject}" + ("\n" + "\n".join(parts) if parts else "")
    fields = {"name":"الاسم", "nick":"اللقب", "mute":"كتم الميكرو", "deaf":"كتم السمع", "timed_out_until":"نهاية الـtimeout", "topic":"وصف القناة", "slowmode_delay":"الـslowmode بالثواني", "user_limit":"عدد البلايص", "bitrate":"جودة الصوت", "nsfw":"تقييد السن", "position":"الترتيب", "hoist":"عرض الرول بوحدو", "mentionable":"منشن الرول", "colour":"اللون"}
    for key, name in fields.items():
        if hasattr(before, key) or hasattr(after, key):
            old, new = getattr(before,key,None), getattr(after,key,None)
            if old != new:
                parts.append(f"{name} ({shown(old)} → {shown(new)})")
    titles = {"member_update":"بدّل إعدادات العضو", "channel_update":"بدّل إعدادات القناة", "channel_delete":"مسح القناة", "channel_create":"خلق قناة", "role_create":"خلق رول", "role_update":"بدّل الرول", "role_delete":"مسح الرول", "bot_add":"زاد البوت", "ban":"عطى بان لـ", "kick":"طرد", "unban":"حيّد البان على", "webhook_create":"خلق webhook"}
    return f"**{titles.get(action, action)}**\nالمنفّذ {actor}\nالهدف {label}" + ("\n" + "\n".join(parts) if parts else "")


@client.event
async def on_audit_log_entry_create(entry):
    if entry.guild.id != scope.id:
        return
    actor = await audit_username(entry.guild, entry.user, entry.user_id)
    target = entry.target
    kind = entry.action.target_type
    target_id = getattr(target, "id", None)
    if kind == "user" or isinstance(target, (discord.Member, discord.User)):
        label = await audit_username(entry.guild, target, target_id)
    else:
        if target_id and not getattr(target, "name", None):
            if kind == "role":
                target = entry.guild.get_role(target_id)
            elif kind in ("channel", "thread"):
                target = entry.guild.get_channel_or_thread(target_id)
        name = getattr(target, "name", None) or getattr(entry.before, "name", None) or getattr(entry.after, "name", None)
        label = discord.utils.escape_markdown(name) if isinstance(name, str) else "الاسم غير متاح"
    subject = ""
    if entry.action.name.startswith("overwrite_"):
        extra = entry.extra
        if isinstance(extra, discord.Role) or getattr(extra, "type", None) is discord.Role:
            role = entry.guild.get_role(extra.id)
            subject = clean(getattr(extra, "name", None) or getattr(role, "name", None) or "رول محذوف")
        else:
            subject = await audit_username(entry.guild, extra, getattr(extra, "id", None))
    urgent = entry.action.name in ("channel_delete", "role_delete", "bot_add", "webhook_create")
    record(entry.guild, "guard" if urgent else "audit", ("⚠️ " if urgent else "⚙️ ") + audit_detail(entry, actor, label, subject))

async def owner(i):
    if i.guild and i.guild.id == scope.id and i.user.id == i.guild.owner_id:
        return True
    await i.response.send_message("هاد الأمر لمول السيرفر.", ephemeral=True)
    return False

@tree.command(guild=scope, description="شوف آخر الأحداث")
async def achw9e3(i: discord.Interaction):
    if await owner(i):
        await i.response.send_message(state.recent()[:1950], ephemeral=True)

@tree.command(guild=scope, description="اقتراح على حساب آخر 24 ساعة")
async def fikra(i: discord.Interaction):
    if await owner(i):
        await i.response.send_message(state.propose(), ephemeral=True)

@tree.command(guild=scope, description="وافق على الاقتراح برقمو")
async def gadha(i: discord.Interaction, numero: int):
    if await owner(i):
        await i.response.send_message(state.approve(numero), ephemeral=True)

async def execute(guild, pid, room):
    # Fetch current channels before retrying a job interrupted after creation.
    channels = await guild.fetch_channels()
    cls = discord.VoiceChannel if room == "gaming-night" else discord.TextChannel
    channel = next((c for c in channels if isinstance(c, cls) and c.name == room), None)
    if channel:
        return f"كاين ديجا {channel.mention}"
    create = guild.create_voice_channel if cls is discord.VoiceChannel else guild.create_text_channel
    channel = await create(room, reason=f"tov4r approved proposal #{pid}")
    return f"تخلق {channel.mention}"

def news_item(kind, detail):
    first, _, body = detail.partition("\n")
    if kind in ("voice_join", "voice_leave") and body.startswith("العضو "):
        user, _, room = body.removeprefix("العضو ").partition("\n")
        if room.startswith("الروم "):
            name = room.removeprefix("الروم ")
            if kind == "voice_leave":
                return "🎙️ نهاية البث", f"**{user}** خرج من **{name}**."
            return "🎙️ التحاق بالفوكال", f"**{user}** دخل لـ **{name}**."
        return "🔄 حركة فالفوكالات", f"**{user}** بدّل البلاصة\n{room}"
    if kind in ("audit", "guard") and body and "**" in first:
        return first.replace("**", ""), body
    sections = {
        "guard": "🚨 تنبيه الحماية", "join": "👋 وجه جديد وسط العشران",
        "leave": "📤 مغادرة السيرفر", "message": "💬 آخر أخبار الشات",
        "suggestion": "💡 اقتراح اليوم", "result": "📢 مستجدات السيرفر",
    }
    return sections.get(kind, "📰 آخر المستجدات"), detail


def bulletin(guild, rows):
    urgent = rows[0][2] == "guard"
    card = discord.Embed(title="🔴 عاجل | تنبيه الحماية" if urgent else "🎙️ آش واقع عند العشران؟",
                         colour=0xE32439 if urgent else 0x8055EF)
    card.set_author(name="L3CHRAN NEWS", icon_url=str(guild.icon.url) if guild.icon else None)
    card.set_footer(text="L3CHRAN • نشرة خاصة بمول السيرفر")
    included = []
    size = 200
    for event_id, ts, kind, detail in rows:
        if (kind == "guard") != urgent:
            break
        headline, body = news_item(kind, detail)
        if len(headline.encode("utf-16-le")) > 380:
            body = headline + "\n" + body
            headline = "📢 تحديث فالسيرفر"
        title = headline
        body = f"<t:{ts}:t>  ·  {body}"
        length = len((title + body).encode("utf-16-le")) // 2
        if size + length > 5800:
            break
        card.add_field(name=title, value=body[:500], inline=False)
        if len(body) > 500:
            card.add_field(name="↳ تتمة", value=body[500:], inline=False)
        size += length + 10
        included.append((event_id,))
    return card, included


def audience(guild):
    roles = [role for role in guild.roles if role.name == "TOV4R Access" and not role.managed
             and role.permissions.value == discord.Permissions(view_channel=True).value]
    return roles[0] if len(roles) == 1 else guild.default_role


def public_layout(guild):
    viewer = audience(guild)
    layout = []
    for category, channels in guild.by_category():
        visible = []
        for channel in channels:
            public = channel.permissions_for(viewer)
            if not public.view_channel or not channel.permissions_for(guild.me).view_channel:
                continue
            voice = isinstance(channel, (discord.VoiceChannel, discord.StageChannel))
            visible.append([channel.name, str(channel.type), public.connect if voice else public.send_messages])
        if visible:
            show = category and category.permissions_for(viewer).view_channel and category.permissions_for(guild.me).view_channel
            layout.append([category.name if show else None, visible])
    return layout


def layout_key(layout):
    return hashlib.sha256(json.dumps(layout).encode()).hexdigest()[:16]


async def apply_room(guild, layout, request):
    if not isinstance(request, dict) or request.get("guild") != str(guild.id):
        return "invalid guild"
    if not isinstance(request.get("expires"), int) or not 0 < request["expires"] - time.time() <= 600:
        return "expired"
    kind, name = request.get("type"), request.get("name")
    if kind not in ("text", "voice") or not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", name):
        return "invalid channel"
    if request.get("layout") != layout_key(layout):
        return "layout changed"
    categories = [c for c in guild.categories if c.name == request.get("category")]
    if len(categories) != 1:
        return "ambiguous category"
    category = categories[0]
    perms = category.permissions_for(guild.me)
    if not (category.permissions_for(audience(guild)).view_channel and perms.view_channel and perms.manage_channels):
        return "permission denied"
    if any(c.name.casefold() == name for c in await guild.fetch_channels()):
        return "already exists"
    create = guild.create_voice_channel if kind == "voice" else guild.create_text_channel
    created = await create(name, category=category, reason="L3CHRAN approved room request")
    state.log("result", f"تخلق {created.mention} من الطلب ديالك")
    return "created"


@tasks.loop(minutes=5)
async def report():
    guild = client.get_guild(scope.id)
    if not guild or guild.unavailable or not guild.me:
        return
    try:
        layout = public_layout(guild)
        key = layout_key(layout)
        counts = dict(state.db.execute(
            "SELECT kind,count(*) FROM events WHERE ts>=unixepoch()-86400 AND kind IN ('message','voice_join','voice_leave','audit') GROUP BY kind"
        ))
        print("L3_ACTIVITY", key, json.dumps([guild.member_count, counts, audience(guild).name]), flush=True)
        if getattr(client, "last_layout", None) != key:
            for index, (category, channels) in enumerate(layout):
                for offset in range(0, len(channels), 6):
                    print("L3_LAYOUT", key, index, offset, json.dumps([category, channels[offset:offset+6]], ensure_ascii=False), flush=True)
            print("L3_COMPLETE", key, len(layout), flush=True)
            client.last_layout = key
        raw = os.getenv("L3_APPROVED_ROOM")
        if raw and not getattr(client, "room_checked", False):
            client.room_checked = True
            result = await apply_room(guild, layout, json.loads(raw))
            print("L3_ROOM", result, flush=True)
    except Exception as error:
        logging.warning("L3 overview error %s", type(error).__name__)


@report.before_loop
async def report_ready():
    await client.wait_until_ready()


@tasks.loop(seconds=15)
async def worker():
    guild = client.get_guild(scope.id)
    if not guild or guild.unavailable:
        return
    if getattr(client, "guard_peer", 0) and time.monotonic() - client.guard_peer > 240:
        state.log("guard", "⚠️ دازو 4 دقايق بلا إشارة من بوت الحماية. شوف واش باقي خدام.")
        client.guard_peer = 0
    db = state.db
    job = db.execute("SELECT id,room FROM plans WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
    if job:
        pid, room = job
        try:
            result = await execute(guild, pid, room)
            outcome = "done"
        except discord.Forbidden:
            result, outcome = "راجع صلاحية Manage Channels.", "failed"
        except discord.HTTPException:
            logging.warning("Discord unavailable during execution, will recheck channel")
            return
        with db:
            db.execute("UPDATE plans SET status=?,result=? WHERE id=?", (outcome, result, pid))
            state.log("result", f"#{pid} · {result}")
    latest = db.execute("SELECT max(ts) FROM events WHERE kind='suggestion'").fetchone()[0] or 0
    if time.time() - latest >= 86400:
        proposal = state.propose()
        if proposal.startswith("#"):
            state.log("suggestion", proposal + " · /gadha")
    rows = db.execute("SELECT id,ts,kind,detail FROM events WHERE sent=0 ORDER BY (kind='guard') DESC, id LIMIT 8").fetchall()
    if rows:
        card, included = bulletin(guild, rows)
        try:
            recipient = client.get_user(guild.owner_id) or await client.fetch_user(guild.owner_id)
            await recipient.send(embed=card)
        except discord.HTTPException:
            logging.warning("Owner DM unavailable. Events retained.")
            return
        with db:
            db.executemany("UPDATE events SET sent=1 WHERE id=?", included)

@worker.before_loop
async def ready():
    await client.wait_until_ready()

NEWS_NAME = "📰・l3chran-news"
NEWS_GUILD = 1575858038676521082
news_counts = {"chat": 0, "voice": 0}


def news_source(channel):
    if not channel or channel.guild.id != NEWS_GUILD or channel.guild.id != scope.id:
        return False
    if channel.name not in {"💬・general", "🇲🇦・darija", "🎮・gaming", "📸・media", "🌍・Earth", "🤖・AI Voice"}:
        return False
    permissions = channel.permissions_for(audience(channel.guild))
    return permissions.view_channel and (permissions.connect if isinstance(channel, discord.VoiceChannel) else permissions.send_messages)


def news_card(guild, counts=None):
    if counts is None:
        headline = "الميك شاعل والعشران فالواجهة 🎙️"
        story = "هنا غادي تلقاو أخبار الشات والفوكال. اللي قال «داخل غير خمس دقايق» وعندو ساعتين فالروم، راه غير كنضحكو معاك 😂"
    else:
        messages, joins = counts["chat"], counts["voice"]
        headline = "الشات سخون والكلافيي طالب الكونجي 😂" if messages >= 10 else "الراديو ديال العشران شاعل 🎧"
        parts = []
        if messages:
            parts.append(f"💬 تسجّلو **{messages}** ميساج فالشات العام.")
        if joins:
            parts.append(f"🎙️ تسجّلات **{joins}** مرّات ديال الدخول للفوكال العام.")
        parts.append("دابا السؤال المهم، شكون غادي ينظّم الماتش؟ 🎮" if joins else "مراسلنا باقي كيقلب على أول واحد قال «المهم نختاصرو» 😂")
        story = "\n\n".join(parts)
    card = discord.Embed(title=headline, description=story, colour=0x8B5CF6, timestamp=discord.utils.utcnow())
    card.set_author(name="L3CHRAN NEWS", icon_url=str(guild.icon.url) if guild.icon else None)
    card.set_footer(text="أخبار العشران • " + ("حصيلة الساعة" if counts else "العدد الأول"))
    return card


async def prepare_news(guild):
    channels = await guild.fetch_channels()
    if any(c.name == NEWS_NAME for c in channels):
        logging.warning("NEWS existing channel, skipping creation")
        return
    categories = [c for c in guild.categories if c.name == "📌・INFORMATION"]
    if len(categories) != 1:
        logging.warning("NEWS category unavailable")
        return
    category = categories[0]
    perms = category.permissions_for(guild.me)
    print("NEWS capability", perms.manage_channels, perms.manage_roles, perms.send_messages, perms.embed_links, flush=True)
    if not perms.manage_channels:
        return
    options = {}
    if perms.manage_roles:
        overwrites = category.overwrites
        for role in (guild.default_role, audience(guild)):
            entry = category.overwrites_for(role)
            entry.send_messages = False
            entry.create_public_threads = False
            entry.create_private_threads = False
            entry.send_messages_in_threads = False
            overwrites[role] = entry
        own = category.overwrites_for(guild.me)
        own.update(view_channel=True, send_messages=True, embed_links=True)
        overwrites[guild.me] = own
        options["overwrites"] = overwrites
    channel = await guild.create_text_channel(NEWS_NAME, category=category, topic="نشرات العشران بالدارجة • حصيلة الشات والفوكال العام", reason="L3CHRAN NEWS launch", **options)
    print("NEWS channel", channel.id, flush=True)
    client.news_id = channel.id
    if news_ready(channel):
        await channel.send(embed=news_card(guild))
        print("NEWS launch delivered", flush=True)


def news_ready(channel):
    if not channel or channel.name != NEWS_NAME:
        return False
    perms = channel.permissions_for(channel.guild.me)
    visible = channel.permissions_for(audience(channel.guild))
    print("NEWS permissions", visible.view_channel, visible.send_messages, perms.send_messages, perms.embed_links, flush=True)
    return visible.view_channel and perms.view_channel and perms.send_messages and perms.embed_links


@tasks.loop(hours=1)
async def community_news():
    guild = client.get_guild(scope.id)
    if not guild or guild.id != NEWS_GUILD or guild.unavailable:
        return
    try:
        if community_news.current_loop == 0:
            await prepare_news(guild)
            return
        counts = news_counts.copy()
        news_counts.update(chat=0, voice=0)
        if counts["chat"] < 10 and counts["voice"] < 5:
            return
        channel = guild.get_channel(getattr(client, "news_id", 0))
        if news_ready(channel):
            await channel.send(embed=news_card(guild, counts))
    except discord.HTTPException as error:
        logging.warning("NEWS failed status=%s code=%s", error.status, error.code)


@community_news.before_loop
async def news_ready_client():
    await client.wait_until_ready()


client.run(os.environ["DISCORD_TOKEN"])


