import asyncio
import json
import logging
import re
import time
from datetime import timedelta
import discord
from discord import app_commands
from discord.ext import commands, tasks
from verification_gate import public_access
from community_tools import read_backup, save_backup
log = logging.getLogger("tov4r.community")
from datetime import datetime
from zoneinfo import ZoneInfo
from verification_gate import access_role
from cosmetics import STARTER_CREDITS, CATALOG

L3_ID = 1575858038676521082
L3_NEWS = 1581479288996372533
PARIS = ZoneInfo("Europe/Paris")
CHAT_NAMES = {"💬・general", "🇲🇦・darija", "🎮・gaming", "📸・media", "🌐・tov4r-community", "🎬・clips"}
VOICE_NAMES = {"🌍・Earth", "🤖・AI Voice"}
DANGER = ("administrator", "manage_guild", "manage_channels", "manage_roles", "manage_webhooks", "ban_members", "kick_members")


GAMES = ("Among Us", "CS2", "Minecraft", "Rocket League", "VALORANT")
EVENTS_ID = 1581480751675867166


def event_window(now):
    day = now.date() + timedelta(days=(6 - now.weekday()) % 7)
    start = datetime(day.year, day.month, day.day, 20, tzinfo=PARIS)
    if now >= start + timedelta(hours=1):
        start += timedelta(days=7)
    return start, start - timedelta(hours=2)


def choices_for(start):
    offset = start.date().toordinal() // 7 % len(GAMES)
    return [GAMES[(offset + i) % len(GAMES)] for i in range(3)]


def poll_buttons(games, closed=False):
    view = discord.ui.View(timeout=None)
    for index, game in enumerate(games):
        view.add_item(discord.ui.Button(label=game, style=discord.ButtonStyle.primary,
                                       custom_id=f"l3_vote_{index}", disabled=closed))
    return view


MILESTONES = (
    ("chat", 10, "💬 مول الهضرة"),
    ("voice", 5, "🎙️ صوت العشران"),
    ("days", 7, "📅 ديما حاضر"),
    ("chat", 100, "🔥 نجم الشات"),
    ("voice", 25, "🎧 نجم الفوكال"),
)


class ProfileShop(discord.ui.View):
    def __init__(self, store, user_id):
        super().__init__(timeout=180)
        self.store = store
        self.user_id = user_id
        for item, (name, category, price, _) in CATALOG.items():
            button = discord.ui.Button(label=f"{name} · {price}", custom_id=f"l3shop:{item}",
                                       style=discord.ButtonStyle.primary, row=0 if category == "theme" else 1)
            button.callback = self.purchase
            self.add_item(button)

    async def purchase(self, interaction):
        if interaction.guild_id != L3_ID or interaction.user.id != self.user_id:
            return await interaction.response.send_message("فتح /shop ديالك.", ephemeral=True)
        item = interaction.data["custom_id"].split(":", 1)[1]
        name, category, _, _ = CATALOG[item]
        result = self.store.cosmetic_buy(L3_ID, self.user_id, item)
        if result == "insufficient":
            return await interaction.response.send_message("الرصيد ما كافيش.", ephemeral=True)
        self.store.cosmetic_equip(L3_ID, self.user_id, category, item)
        account = self.store.cosmetic_account(L3_ID, self.user_id)
        await interaction.response.edit_message(embed=self.card(account, name), view=self)

    def card(self, account, selected=None):
        for button in self.children:
            key = button.custom_id.split(":", 1)[1]
            name, category, price, _ = CATALOG[key]
            owned = key in account["items"]
            button.label = f"لبس {name}" if owned else f"شري {name} · {price}"
            button.disabled = account[category] == key
            if button.disabled:
                button.label = f"✓ {name}"
        card = discord.Embed(title="🛍️ L3CHRAN SHOP", colour=0x875BFC,
            description=f"🪙 **{account['credits']} Coins**\nالسطر الأول ألوان البروفايل، والثاني بادجات. زر الشراء كيخصم الثمن وكيجهّز الاختيار مباشرة. تبديل حاجة عندك مجاني.")
        if selected:
            card.add_field(name="تفعّل فالبروفايل", value=selected)
        card.set_footer(text="أول مشاركة فالنهار +10 • كل نقطة شات +1 • كل نقطة فوكال +3 • سقف النشاط 50 فالنهار")
        return card


class L3Community(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.store = bot.store
        self.lock = asyncio.Lock()
        self.store.run("CREATE TABLE IF NOT EXISTS l3_state (key TEXT PRIMARY KEY, value TEXT)")
        self.store.run("CREATE TABLE IF NOT EXISTS l3_activity (day TEXT, person INTEGER, kind TEXT, total INTEGER, last REAL, PRIMARY KEY(day,person,kind))")
        self.store.run("""CREATE TABLE IF NOT EXISTS l3_rewards(
            person INTEGER PRIMARY KEY, day TEXT, earned INTEGER, chat INTEGER, voice INTEGER, days INTEGER)""")
        self.store.run("""CREATE TABLE IF NOT EXISTS l3_missions(
            day TEXT, person INTEGER, paid INTEGER, PRIMARY KEY(day,person))""")
        self.settle_today()
        self.tick.start()

    def cog_unload(self):
        self.tick.cancel()

    def get(self, key, default=None):
        row = self.store.one("SELECT value FROM l3_state WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def put(self, key, value):
        self.store.run("INSERT OR REPLACE INTO l3_state VALUES(?,?)", (key,json.dumps(value)))

    def count(self, member, channel, kind):
        if member.bot or member.guild.id != L3_ID or not channel:
            return
        names = CHAT_NAMES if kind == "chat" else VOICE_NAMES
        if channel.name not in names or not public_access(self.bot, member.guild, channel):
            return
        day = datetime.now(PARIS).date().isoformat()
        delay = 30 if kind == "chat" else 600
        self.credit(member.id, kind, day, time.time(), delay)

    def credit(self, person, kind, day, now, delay):
        db = self.store.db
        with db:
            accepted = db.execute("""INSERT INTO l3_activity VALUES(?,?,?,1,?)
                ON CONFLICT(day,person,kind) DO UPDATE SET total=total+1,last=excluded.last
                WHERE excluded.last-last>=?""", (day,person,kind,now,delay))
            if not accepted.rowcount:
                return
            db.execute("INSERT OR IGNORE INTO l3_rewards VALUES(?, '', 0, 0, 0, 0)",(person,))
            row = db.execute("SELECT * FROM l3_rewards WHERE person=?", (person,)).fetchone()
            fresh = row["day"] != day
            earned = 0 if fresh else row["earned"]
            gain = min(50-earned, 3 if kind == "voice" else 1)
            before = dict(row)
            totals = dict(row)
            totals[kind] += 1
            totals["days"] += int(fresh)
            bonus = sum(25 for field, goal, _ in MILESTONES if before[field] < goal <= totals[field])
            db.execute("UPDATE l3_rewards SET day=?,earned=?,chat=?,voice=?,days=? WHERE person=?",
                       (day,earned+gain,totals["chat"],totals["voice"],totals["days"],person))
            db.execute("INSERT OR IGNORE INTO cosmetic_wallet(guild,user,credits) VALUES(?,?,?)",
                       (L3_ID,person,STARTER_CREDITS))
            db.execute("UPDATE cosmetic_wallet SET credits=credits+? WHERE guild=? AND user=?",
                       (gain + bonus + (10 if fresh else 0), L3_ID,person))

            self.pay_missions(db, day, person)

    def pay_missions(self, db, day, person):
        counts = dict(db.execute("SELECT kind,total FROM l3_activity WHERE day=? AND person=?", (day,person)).fetchall())
        chat, voice = counts.get("chat",0)>=5, counts.get("voice",0)>=2
        due = 10*chat + 10*voice + 15*(chat and voice)
        if not due:
            return
        prev = db.execute("SELECT paid FROM l3_missions WHERE day=? AND person=?", (day,person)).fetchone()
        delta = due - (prev[0] if prev else 0)
        if delta>0 and db.execute("UPDATE cosmetic_wallet SET credits=credits+? WHERE guild=? AND user=?",
                                 (delta,L3_ID,person)).rowcount:
            db.execute("INSERT OR REPLACE INTO l3_missions VALUES(?,?,?)",(day,person,due))

    def settle_today(self):
        day = datetime.now(PARIS).date().isoformat()
        with self.store.db as db:
            for row in db.execute("SELECT DISTINCT person FROM l3_activity WHERE day=?",(day,)).fetchall():
                self.pay_missions(db, day, row[0])
            db.execute("DELETE FROM l3_missions WHERE day<?",(day,))

    async def daily_board(self,guild,now):
        day = now.date().isoformat()
        if now.hour < 10 or self.get("board_day")==day or not self.get("board_enabled",True):
            return
        channel = guild.get_channel(L3_NEWS)
        if not channel or not public_access(self.bot,guild,channel):
            return
        self.settle_today()
        card = discord.Embed(title="🎯 تحديات اليوم • 35 Coins",colour=0x9B75FF,
            description="💬 جمع 5 نقاط فالشات العام • **+10**\nكل 30 ثانية كتتحسب رسالة وحدة.\n\n🎙️ دخل لـ Earth أو AI Voice جوج مرات بفارق 10 دقايق على الأقل • **+10**\n\n🏆 كمّل بجوج • **+15** زيادة\nالمكافآت كتوصل بوحدها. شوف الرصيد فـ /wallet")
        card.set_footer(text=f"L3CHRAN • {day} • كتعاود من الصفر فنص الليل بتوقيت باريس")
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="شوف تقدّمي اليوم",custom_id="l3_my_day",style=discord.ButtonStyle.primary))
        await channel.send(embed=card,view=view,allowed_mentions=discord.AllowedMentions.none())
        view.stop()
        self.put("board_day",day)

    async def revive(self,guild,now):
        day = now.date().isoformat()
        if not (12<=now.hour<21 and now.minute%5==0) or self.get("prompt_day")==day or not self.get("prompt_enabled",True):
            return
        rooms = [c for c in guild.text_channels if c.name=="💬・general" and public_access(self.bot,guild,c)]
        if len(rooms)!=1:
            return
        room = rooms[0]
        latest = [m async for m in room.history(limit=1)]
        if not latest or latest[0].author.bot or latest[0].webhook_id or now-latest[0].created_at < timedelta(hours=3):
            return
        if room.last_message_id and room.last_message_id != latest[0].id:
            return
        questions = ("🎮 شنو اللعبة اللي باغين نجربوها مجموعين هاد السيمانة؟",
                     "🎤 شكون عندو شي لقطة مضحكة من آخر گيم؟",
                     "🕹️ إلا قدرتو ترجعو لعبة قديمة وحدة، شنو تختارو؟",
                     "🏆 شنو أحسن نصيحة عطاها ليك شي واحد فگيم؟",
                     "🌍 إلا صايبنا عالم Minecraft، شنو أول حاجة نبنيو؟")
        index = self.get("prompt_index",0)
        if self.get("prompt_enabled",True):
            await room.send(questions[index%len(questions)],allowed_mentions=discord.AllowedMentions.none())
            self.put("prompt_day",day)
            self.put("prompt_index",index+1)

    def achievements(self, person):
        totals = self.store.one("SELECT * FROM l3_rewards WHERE person=?", (person,)) or {}
        return [label for field, goal, label in MILESTONES if totals.get(field,0) >= goal]

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if after.channel and before.channel != after.channel:
            self.count(member, after.channel, "voice")

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        if entry.guild.id != L3_ID or not self.store.config(L3_ID)["security_enabled"]:
            return
        if entry.action.name == "member_role_update":
            roles = getattr(entry.after, "roles", [])
            risks = [role.name for role in roles if isinstance(role, discord.Role) and any(getattr(role.permissions,k) for k in DANGER)]
        elif entry.action.name in ("role_create","role_update"):
            before = getattr(entry.before, "permissions", None)
            after = getattr(entry.after, "permissions", None)
            risks = [k for k in DANGER if getattr(after,k,False) and not getattr(before,k,False)]
        else:
            return
        if risks:
            actor = getattr(entry.user, "name", None) or "غير متاح"
            target = getattr(entry.target, "name", None) or "راجع سجل الإدارة"
            await self.bot.security_alert(entry.guild, "صلاحيات حساسة", f"المنفّذ {actor} · الهدف {target} · {', '.join(risks)}")

    async def setup_rooms(self, guild):
        if self.get("installed"):
            return
        from server_manager import snapshot
        if not self.get("pre_setup"):
            self.put("pre_setup",save_backup(self.store,L3_ID,snapshot(guild)))
        news = guild.get_channel(L3_NEWS)
        general = discord.utils.get(guild.text_channels, name="💬・general")
        if not news or not general:
            return
        for key, name, template, topic in [
            ("hall","🏆・hall-of-fame",news,"نجوم الأسبوع فالكتابة والفوكال • كل اثنين"),
            ("events","🎉・events",news,"مواعيد اللعب والتصويت على الأنشطة • Among Us و CS2"),
            ("clips","🎬・clips",general,"شارك أحسن لقطة ديالك من اللعب 🎮")]:
            channel = guild.get_channel(self.get(key,0))
            if not channel:
                channel = discord.utils.get(guild.text_channels, name=name)
                if not channel:
                    channel = await guild.create_text_channel(name, category=template.category,
                        overwrites=template.overwrites, topic=topic, reason="L3CHRAN community setup")
                self.put(key,channel.id)
            if not public_access(self.bot,guild,channel):
                raise ValueError("room visibility")
            log.info("L3 room %s %s write=%s",key,channel.id,channel.permissions_for(guild.me).send_messages)
        topics = {"💬・general":"الهضرة اليومية والتعارف بين العشران",
                  "🇲🇦・darija":"الهضرة بالدارجة، النكت والميمز المغربية",
                  "🌐・tov4r-community":"أفكار وتنسيق مشاريع وأنشطة الكوميونوتي"}
        for channel in guild.text_channels:
            if channel.name in topics and not channel.topic and public_access(self.bot,guild,channel):
                await channel.edit(topic=topics[channel.name], reason="Clarify L3CHRAN chat topics")
        destination = discord.utils.get(guild.categories,name="🔊・TOV4R • VOICE")
        if destination:
            for channel in guild.voice_channels:
                if channel.name in VOICE_NAMES and getattr(channel.category,"name",None) == "🔊・VOICE":
                    await channel.edit(category=destination,sync_permissions=False,reason="Group L3CHRAN voice channels")
        self.put("installed",True)
        log.info("L3 community setup complete")

    @commands.Cog.listener()
    async def on_interaction(self, interaction):
        if (interaction.guild_id == L3_ID and interaction.channel_id == L3_NEWS
                and (interaction.data or {}).get("custom_id")=="l3_my_day"):
            args = (datetime.now(PARIS).date().isoformat(),interaction.user.id)
            counts = {r["kind"]:r["total"] for r in self.store.all("SELECT kind,total FROM l3_activity WHERE day=? AND person=?",args)}
            reward = self.store.one("SELECT paid FROM l3_missions WHERE day=? AND person=?",args)
            await interaction.response.send_message(
                f"🎯 تقدّمك اليوم\n💬 الشات {min(5,counts.get('chat',0))}/5\n🎙️ الفوكال {min(2,counts.get('voice',0))}/2\n🪙 ربحتي {reward['paid'] if reward else 0}/35 Coins من التحديات",ephemeral=True)
            return
        if interaction.guild_id != L3_ID or interaction.channel_id != EVENTS_ID:
            return
        custom = (interaction.data or {}).get("custom_id", "")
        if not re.fullmatch(r"l3_vote_[012]", custom) or not interaction.message or interaction.user.bot:
            return
        poll = self.get("poll", {})
        if interaction.message.id != poll.get("message") or time.time() >= poll["close"]:
            await interaction.response.send_message("هاد التصويت تسدّ.", ephemeral=True)
            return
        choice = int(custom[-1])
        poll["votes"][str(interaction.user.id)] = choice
        self.put("poll", poll)
        game = poll["games"][choice]
        await interaction.response.send_message(f"تسجّل صوتك لـ **{game}** ✅ تقدر تبدّلو قبل ما يسد التصويت.", ephemeral=True)

    async def game_headline(self, phase, fallback):
        agent = self.bot.get_cog("AIAgent")
        if agent and agent.key and time.time() >= self.get("ai_retry", 0):
            try:
                line = await agent.response_text({
                    "model": agent.model, "store": False, "max_output_tokens": 90,
                    "instructions": "Write just one funny, friendly news headline for a teen gaming group in Moroccan Darija, Arabic script. Joke about choosing games or getting the squad ready. No personal names, game names, numbers, links, insults, dates, mentions or invented claims.",
                    "input": phase,
                })
                line = line.strip()
                if 3 <= len(line) <= 100 and re.search(r"[\u0621-\u064a]", line) and not re.search(r"[@<>#\d]|https|\n", line):
                    log.info("L3 AI news generated")
                    return line
            except Exception as error:
                self.put("ai_retry", int(time.time()) + 21600)
                log.warning("L3 AI news fallback status=%s code=%s", getattr(error,"status",0), getattr(error, "code", type(error).__name__))
        if "about to begin" in phase:
            return fallback
        headlines = ("السكواد باقي ما تفاهمش على اللعبة 😂", "اللي قال أي لعبة دابا عندو فرصة يختار 🎮", "صوّت قبل ما يختار ليك مول الميك 🎙️", "العشران فاجتماع طارئ على شنو نلعبو 😂")
        return headlines[(datetime.now(PARIS).date().toordinal() // 7) % len(headlines)]

    async def weekly_event(self, guild, now):
        start, close = event_window(now)
        if now < start - timedelta(days=2, hours=2) or now >= start:
            return
        channel = guild.get_channel(EVENTS_ID)
        if not channel or not public_access(self.bot, guild, channel):
            return
        stamp = int(start.timestamp())
        poll = self.get("poll", {})
        if poll.get("start") != stamp:
            games = choices_for(start)
            card = discord.Embed(title="🎮 شنو نلعبو هاد الأحد؟", colour=0x875BFC,
                description=f"موعد اللعب <t:{stamp}:F>\nالتصويت كيسد <t:{int(close.timestamp())}:R>\n\nاختار لعبة من التحت. آخر اختيار ديالك هو اللي كيتحسب.")
            card.set_footer(text="L3CHRAN • فالتعادل كنختارو أول لعبة من المتعادلين")
            if now < close:
                message = await channel.send(embed=card, view=poll_buttons(games), allowed_mentions=discord.AllowedMentions.none())
                message_id = message.id
                log.info("L3 poll posted %s", message_id)
            else:
                message_id = None
            poll = {"start":stamp, "close":int(close.timestamp()), "message":message_id,
                    "games":games, "votes":{}}
            self.put("poll", poll)
        if now < close:
            if poll.get("announced") and self.get("previewed") != stamp and self.get("ai_retry",0):
                self.put("previewed", stamp)
                self.put("ai_retry", 0)
                title = await self.game_headline("Game night is about to begin, a funny microphone joke", "العشران واجدين؟ 🎮")
                if not self.get("ai_retry"):
                    self.put("reminder_title", [stamp, title])
            if not poll.get("announced"):
                news = guild.get_channel(L3_NEWS)
                if news and public_access(self.bot, guild, news):
                    title = await self.game_headline("The weekly game vote is open", "السكواد باقي ما تفاهمش على اللعبة 😂")
                    link = f"https://discord.com/channels/{L3_ID}/{EVENTS_ID}/{poll['message']}"
                    card = discord.Embed(title=title, description=" 🎮 ".join(poll["games"]) +
                        f"\n\n[صوّت هنا]({link}) قبل <t:{poll['close']}:t>\nالتجمع <t:{stamp}:F>", colour=0x875BFC)
                    card.set_author(name="L3CHRAN NEWS • تصويت الأسبوع")
                    sent = await news.send(embed=card, allowed_mentions=discord.AllowedMentions.none())
                    self.put("poll", {**self.get("poll"), "announced":True})
                    log.info("L3 vote news posted %s", sent.id)
            return
        if not poll.get("winner"):
            votes = list(poll["votes"].values())
            scores = [votes.count(i) for i in range(3)]
            winner = poll["games"][scores.index(max(scores))]
            title = "🏆 نتيجة التصويت" if votes else "🎮 اختيار تلقائي • ما تسجّل حتى صوت"
            results = "\n".join(f"{game} • {score}" for game, score in zip(poll["games"], scores))
            card = discord.Embed(title=title, description=f"**{winner}** · <t:{stamp}:F>\n\n{results}", colour=0xFFBC42)
            await channel.send(embed=card, allowed_mentions=discord.AllowedMentions.none())
            poll.update(winner=winner, votes={})
            self.put("poll", poll)
            if poll["message"]:
                try:
                    await channel.get_partial_message(poll["message"]).edit(view=poll_buttons(poll["games"], True))
                except discord.HTTPException:
                    log.warning("L3 vote closed but buttons could not be disabled")
        if now >= start - timedelta(minutes=15) and not poll.get("reminded"):
            rooms = [c for c in guild.voice_channels if c.name == "🌍・Earth" and public_access(self.bot,guild,c)]
            place = rooms[0].mention if rooms else "الفوكال العام"
            preview = self.get("reminder_title", [])
            intro = preview[1] + "\n" if preview and preview[0] == stamp else ""
            await channel.send(intro + f"⏰ **{poll['winner']}** غادي تبدا <t:{stamp}:R>! التجمع فـ {place} 🎧",
                               allowed_mentions=discord.AllowedMentions.none())
            self.put("poll", {**poll, "reminded": True})

    async def headline(self, chat, voice):
        agent = self.bot.get_cog("AIAgent")
        lines = ("الميك طلب استراحة قهوة ☕", "من استوديو العشران مباشرة 🎙️", "شكون قال غير خمس دقايق؟ 😂") if voice else ("الكلافيي خدام اليوم 😂", "موجز الأخبار من قلب الشات 📰", "العشران حاضرين بالحروف ⌨️")
        fallback = lines[(datetime.now(PARIS).date().toordinal()+chat+voice) % len(lines)]
        if agent and agent.key and time.time() >= self.get('ai_retry',0):
            try:
                line = await agent.response_text({"model":agent.model,"store":False,"max_output_tokens":100,
                    "instructions":"Write one short playful Moroccan Darija news headline in Arabic script for a teen gaming group. Only a light joke about chat or microphones. No people, invented events, numbers, links, insults or mentions.",
                    "input":f"Chat participation points {chat}, voice points {voice}"})
                if 3 <= len(line) <= 100 and not re.search(r"[@<>#\d]|https|\n",line):
                    return line
            except Exception as error:
                log.warning("L3 headline fallback %s",getattr(error,"code",type(error).__name__))
        return fallback

    async def digest(self,guild,now):
        today = now.date()
        day = today.isoformat()
        if now.hour >= 22 and self.get("daily") != day:
            counts = {r["kind"]:r["n"] for r in self.store.all("SELECT kind,SUM(total) n FROM l3_activity WHERE day=? GROUP BY kind",(day,))}
            chat,voice = counts.get("chat",0),counts.get("voice",0)
            text = f"💬 {chat} نقطة مشاركة فالشات\n🎙️ {voice} نقطة فالفوكال"
            if self.get("daily_dm") != day and await self.bot.guard_send(L3_ID,{"alert":"حصيلة اليوم • "+text}):
                self.put("daily_dm",day)
            if chat or voice:
                channel = guild.get_channel(L3_NEWS)
                if not channel or not public_access(self.bot,guild,channel):
                    return
                card = discord.Embed(title=await self.headline(chat,voice),description=text,colour=0x875BFC)
                card.set_author(name="L3CHRAN NEWS • حصيلة النهار")
                card.set_footer(text="نقطة كل 30 ثانية للشات وكل 10 دقايق لدخول الفوكال")
                await channel.send(embed=card,allowed_mentions=discord.AllowedMentions.none())
            self.put("daily",day)
        monday = today - timedelta(days=today.weekday())
        week = monday.isoformat()
        start = (monday-timedelta(days=7)).isoformat()
        if self.get("week") != week:
            card = discord.Embed(title="🏆 نجوم الأسبوع ديال العشران",colour=0xF5B640)
            for kind,title in (("chat","💬 الشات"),("voice","🎙️ الفوكال")):
                rows = self.store.all("SELECT person,SUM(total) n FROM l3_activity WHERE day>=? AND day<? AND kind=? GROUP BY person ORDER BY n DESC,person LIMIT 10",(start,week,kind))
                for row in rows:
                    member = guild.get_member(row["person"])
                    if member:
                        card.add_field(name=title,value=f"@{discord.utils.escape_markdown(member.name)} • {row['n']} نقطة",inline=False)
                        break
            if card.fields:
                channel = guild.get_channel(self.get("hall",0))
                if not channel or not public_access(self.bot,guild,channel):
                    return
                card.set_footer(text=f"{start} • حتى {(monday-timedelta(days=1)).isoformat()}")
                await channel.send(embed=card,allowed_mentions=discord.AllowedMentions.none())
            self.put("week",week)
            self.store.run("DELETE FROM l3_activity WHERE day<?",(start,))

    async def announce_v4(self, guild):
        key = "announcement_v4_dec2026"
        if self.get(key):
            return
        rooms = [c for c in guild.text_channels if c.name == "📢・announcements" and public_access(self.bot, guild, c)]
        if len(rooms) != 1:
            log.warning("V4 announcement channel ambiguous")
            return
        room = rooms[0]
        card = discord.Embed(title="🔥 L3CHRAN V4 وصلات!", colour=0x875BFC,
            description="العشران، دابا الهضرة فالشات والدخول للفوكال كيربّحوكم **Coins** باش تزيّنو البروفايل ديالكم. شكون فيكم غادي يجمع الإنجازات الخمسة اللول؟ 👀")
        card.add_field(name="🪙 كيفاش تربح Coins؟", inline=False, value=
            "**+10** مع أول مشاركة محسوبة كل نهار\n**+1** على ميساج فالشات العام كل 30 ثانية\n**+3** على الدخول للفوكال العام كل 10 دقايق\n"
            "السقف ديال الشات والفوكال مجموعين **50 Coin فالنهار**. بونيس النهار والإنجازات كيتزادو فوقها.")
        card.add_field(name="🏆 كل إنجاز جديد كيربّحك 25 Coin", inline=False, value=
            "💬 **مول الهضرة** • 10 نقط فالشات\n🔥 **نجم الشات** • 100 نقطة فالشات\n"
            "🎙️ **صوت العشران** • 5 دخولات محسوبة للفوكال\n🎧 **نجم الفوكال** • 25 دخلة محسوبة\n📅 **ديما حاضر** • شارك فـ7 أيام مختلفة")
        card.add_field(name="🛍️ فين تصرف الرصيد؟", inline=False, value=
            "`/shop` اختار لون ولا بادج للبروفايل بالأزرار\n`/wallet` شوف الرصيد وشحال بقالك للإنجاز الجاي\n`/profile` شوف الإنجازات ديالك")
        card.add_field(name="🛡️ Anti-Scam", inline=False, value="فعّلنا الحماية من بعض روابط Discord المزوّرة وعروض Nitro المشبوهة. إلا شكّيتي فشي رابط، بلّغ الإدارة قبل ما تفتحو.")
        card.set_footer(text="L3CHRAN • المكافآت كتتحسب بوحدها من نهار تفعّلات V4")
        if not self.store.run("INSERT OR IGNORE INTO l3_state VALUES(?,?)",(key,json.dumps("sending"))).rowcount:
            return
        sent = await room.send(embed=card, allowed_mentions=discord.AllowedMentions.none())
        self.put(key, sent.jump_url)
        log.info("V4 announcement delivered %s",sent.jump_url)

    @tasks.loop(minutes=1)
    async def tick(self):
        guild = self.bot.get_guild(L3_ID)
        if not guild or guild.unavailable:
            return
        try:
            async with self.lock:
                await self.setup_rooms(guild)
                await self.announce_v4(guild)
                now = datetime.now(PARIS)
                try:
                    await self.weekly_event(guild,now)
                except Exception:
                    log.exception("L3 event update failed")
                if not self.get("frozen",{}):
                    for action in (self.daily_board,self.revive):
                        try:
                            await action(guild,now)
                        except Exception:
                            log.exception("L3 %s failed",action.__name__)
                await self.digest(guild,now)
        except Exception:
            log.exception("L3 community update failed")

    @tick.before_loop
    async def wait_ready(self):
        await self.bot.wait_until_ready()

    async def owner_request(self, i):
        if i.guild_id != L3_ID or i.user.id != i.guild.owner_id:
            await i.response.send_message("هاد الأمر لمول السيرفر فقط.",ephemeral=True)
            return False
        await i.response.defer(ephemeral=True)
        return True

    @app_commands.command(name="lockdown",description="Owner • Preview or freeze public chat and voice entry, or unlock")
    async def lockdown(self,i:discord.Interaction,enable:bool,confirm:bool=False):
        if not await self.owner_request(i):
            return
        async with self.lock:
            guild = i.guild
            saved = self.get("frozen",{})
            targets = [c for c in guild.channels if isinstance(c,(discord.TextChannel,discord.VoiceChannel)) and public_access(self.bot,guild,c)]
            if not confirm:
                await i.followup.send(f"قنوات عامة {len(targets)} · تغييرات محفوظة {len(saved)}. enable=True كيوقف الكتابة ودخول الفوكال للرول العام ورول التحقق. enable=False كيرجعهم. للتطبيق confirm=True",ephemeral=True)
                return
            failed = 0
            changed = 0
            if enable:
                for channel in targets:
                    fields = ["connect"] if isinstance(channel,discord.VoiceChannel) else ["send_messages","send_messages_in_threads","create_public_threads","create_private_threads"]
                    roles = [guild.default_role,access_role(self.bot,guild)]
                    for role in roles:
                        if not role:
                            continue
                        key = f"{channel.id}/{role.id}"
                        ow = channel.overwrites_for(role)
                        if key not in saved:
                            saved[key] = {f:getattr(ow,f) for f in fields if getattr(ow,f) is not False}
                            if not saved[key]:
                                saved.pop(key)
                                continue
                            self.put("frozen",saved)
                        ow.update(**{f:False for f in saved[key]})
                        try:
                            await channel.set_permissions(role,overwrite=ow,reason="Owner emergency lockdown")
                            changed += 1
                        except discord.HTTPException:
                            failed += 1
            else:
                for key, fields in list(saved.items()):
                    channel_id,role_id = map(int,key.split("/"))
                    channel, role = guild.get_channel(channel_id),guild.get_role(role_id)
                    if channel and role:
                        ow = channel.overwrites_for(role)
                        for field,value in fields.items():
                            if getattr(ow,field) is False:
                                setattr(ow,field,value)
                        try:
                            await channel.set_permissions(role,overwrite=None if ow.is_empty() else ow,reason="Owner unlock")
                            changed += 1
                        except discord.HTTPException:
                            failed += 1
                            continue
                    saved.pop(key)
                    self.put("frozen",saved)
            await i.followup.send(f"تغييرات الصلاحيات {changed} · تعذّر {failed} · محفوظ للاسترجاع {len(saved)}",ephemeral=True)

    @app_commands.command(name="restore",description="Owner • Preview or recreate missing roles, categories, text and voice channels")
    async def restore(self,i:discord.Interaction,backup_id:int,confirm:bool=False):
        if not await self.owner_request(i):
            return
        async with self.lock:
            if self.get("frozen"):
                await i.followup.send("فكّ lockdown قبل الاسترجاع.",ephemeral=True)
                return
            try:
                data = read_backup(self.store,L3_ID,backup_id)["structure"]
            except (ValueError,KeyError):
                await i.followup.send("راجع رقم النسخة فـ /backup_list.",ephemeral=True)
                return
            guild = i.guild
            ids = self.get("restored",{})
            def resolved(item):
                return ids.get(item,int(item))
            roles = [r for r in data["roles"] if not r["managed"] and not r["is_everyone"] and not guild.get_role(resolved(r["id"]))]
            channels = [c for c in data["channels"] if c["type"] in ("text","voice","category") and not guild.get_channel(resolved(c["id"]))]
            channels.sort(key=lambda c:c["type"]!="category")
            if not confirm:
                names = "، ".join(discord.utils.escape_markdown(r["name"]) for r in roles+channels)
                await i.followup.send(f"رولات ناقصة {len(roles)} · قنوات وأقسام {len(channels)}\n{names[:1350]}\nالرولات كتترجع بلا أعضاء. كنستثنيو الصلاحيات الإدارية والأسماء المتكررة. للتطبيق confirm=True",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
                return
            replaced = {}
            skipped = []
            for r in roles:
                if discord.utils.get(guild.roles,name=r["name"]) or any(p in DANGER for p in r["permissions"]):
                    skipped.append(r["name"])
                    continue
                try:
                    role = await guild.create_role(name=r["name"],permissions=discord.Permissions(**{p:True for p in r["permissions"]}),colour=discord.Colour(r["color"]),reason="Owner backup restore")
                except (discord.HTTPException,TypeError):
                    skipped.append(r["name"])
                    continue
                replaced[r["id"]] = role
                ids[r["id"]] = role.id
                self.put("restored",ids)
            for c in channels:
                parent = c["category_id"]
                category = (replaced.get(parent) or guild.get_channel(resolved(parent))) if parent else None
                if (parent and not isinstance(category,discord.CategoryChannel)) or any(x.name==c["name"] and x.category_id==getattr(category,"id",None) for x in guild.channels):
                    skipped.append(c["name"])
                    continue
                overwrites = {}
                for ow in c["overwrites"]:
                    target = replaced.get(ow["id"]) or guild.get_role(resolved(ow["id"])) if ow["type"]=="role" else guild.get_member(int(ow["id"]))
                    if not target:
                        break
                    overwrites[target] = discord.PermissionOverwrite.from_pair(discord.Permissions(int(ow["allow_bits"])),discord.Permissions(int(ow["deny_bits"])))
                if len(overwrites)!=len(c["overwrites"]):
                    skipped.append(c["name"])
                    continue
                options = {"overwrites":overwrites,"reason":"Owner backup restore"}
                if c["type"]!="category":
                    options["category"] = category
                create = {"category":guild.create_category,"voice":guild.create_voice_channel,"text":guild.create_text_channel}[c["type"]]
                try:
                    room = await create(c["name"],**options)
                except discord.HTTPException:
                    skipped.append(c["name"])
                    continue
                replaced[c["id"]] = room
                ids[c["id"]] = room.id
                self.put("restored",ids)
                for key in ("hall","events","clips"):
                    if self.get(key)==int(c["id"]):
                        self.put(key,room.id)
            await i.followup.send(f"ترجّعو {len(replaced)} · خاص مراجعة {len(skipped)}\n" + "، ".join(skipped)[:1300],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())

