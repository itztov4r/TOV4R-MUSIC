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


GAMES = ("Among Us", "CS2", "Minecraft", "Rocket League", "VALORANT", "Free Fire")
EVENTS_ID = 1581480751675867166


def quiz_data(day):
    games = [
        ("فاش من لعبة كاين Creeper؟",("Among Us","Minecraft","CS2"),1),
        ("شنو سميت الكرة بالمواطر؟",("Rocket League","VALORANT","Minecraft"),0),
        ("فاش من لعبة كاين Impostor و Crewmates؟",("CS2","Rocket League","Among Us"),2),
        ("فاش من لعبة كاينة الخريطة Mirage؟",("Minecraft","CS2","Among Us"),1),
        ("فاش من لعبة كاينة Jett؟",("VALORANT","Rocket League","Among Us"),0),
        ("شنو كتقصد GG فآخر الماتش؟",("Go Goal","Game Group","Good Game"),2),
        ("شحال من لاعب ففريق واحد فـ Rocket League Standard؟",("3","4","5"),0),
        ("شنو كتعني AFK؟",("All For Kings","Away From Keyboard","A Fast Kick"),1)]
    return games[(datetime.fromisoformat(day).toordinal()//7)%len(games)]


def news_png(stamp,chat,voice):
    import io
    from PIL import Image,ImageDraw,ImageFont
    im = Image.new("RGB",(900,312),"#10111e")
    d = ImageDraw.Draw(im)
    for x in range(900):
        d.line((x,0,x,311),fill=(18+x//22,16,32+x//18))
    for k in range(8):
        d.arc((610+k*13,-160+k*13,1140-k*13,370-k*13),95,265,fill=(110+14*k,40,89+12*k),width=4)
    def label(x,y,t,size,color="#ffffff"):
        d.text((x,y),t,font=ImageFont.load_default(size=size),fill=color)
    d.rounded_rectangle((38,27,51,54),5,fill="#ff496d")
    label(64,27,"L3CHRAN    /    NEWS",24)
    label(455,29,stamp,23)
    for y,key,n,color in ((96,"CHAT",chat,"#ff5679"),(188,"VOICE",voice,"#b497ff")):
        label(40,y,key,24,color)
        label(192,y-10,str(n),38)
        d.rounded_rectangle((40,y+46,568,y+60),7,fill="#463450")
        width = round(528*n/max(chat,voice,1))
        if width:
            d.rounded_rectangle((40,y+46,40+width,y+60),min(7,width//2),fill=color)
    label(40,275,"PUBLIC ACTIVITY    /    POINTS",16,"#c7bfdd")
    out = io.BytesIO()
    im.save(out,format="PNG")
    out.seek(0)
    return out


async def send_news(channel,card,stamp,chat,voice):
    opts = {"allowed_mentions":discord.AllowedMentions.none()}
    if channel.permissions_for(channel.guild.me).attach_files:
        try:
            pic = await asyncio.to_thread(news_png,stamp,chat,voice)
            opts["file"] = discord.File(pic,filename="news.png")
            card.set_image(url="attachment://news.png")
        except Exception:
            log.exception("L3 news image unavailable")
    await channel.send(embed=card,**opts)


def event_window(now):
    day = now.date() + timedelta(days=(6 - now.weekday()) % 7)
    start = datetime(day.year, day.month, day.day, 20, tzinfo=PARIS)
    if now >= start + timedelta(hours=1):
        start += timedelta(days=7)
    return start, start - timedelta(hours=2)


def choices_for(start):
    offset = start.date().toordinal() // 7 % (len(GAMES)-1)
    return [GAMES[(offset + i) % (len(GAMES)-1)] for i in range(3)] + ["Free Fire"]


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


class BirthdayForm(discord.ui.Modal, title="🎂 تهنئة علنية فـ News"):
    stamp = discord.ui.TextInput(label="نهار وشهر فقط • خليه خاوي باش تلغي",placeholder="25/12",max_length=5,required=False)

    def __init__(self, cog):
        super().__init__(timeout=180)
        self.cog = cog

    async def on_submit(self, i):
        if i.guild_id != L3_ID or self.cog.get("frozen",{}):
            return await i.response.send_message("الخدمة موقوفة دابا.",ephemeral=True)
        value = self.stamp.value.strip()
        if value:
            try:
                day = datetime.strptime(value+"/2000","%d/%m/%Y").strftime("%m-%d")
            except ValueError:
                return await i.response.send_message("كتب تاريخ صحيح بحال 25/12 بلا العام.",ephemeral=True)
            self.cog.store.run("DELETE FROM community_birthdays WHERE guild=? AND user=?",(L3_ID,i.user.id))
            self.cog.store.run("INSERT INTO l7_social(person,bday) VALUES(?,?) ON CONFLICT(person) DO UPDATE SET bday=excluded.bday",(i.user.id,day))
            msg = "تسجّل النهار والشهر. غادي نهنّيوك فـ News. للإلغاء صيفط نفس الخانة خاوية."
        else:
            self.cog.store.run("DELETE FROM community_birthdays WHERE guild=? AND user=?",(L3_ID,i.user.id))
            self.cog.store.run("UPDATE l7_social SET bday=NULL WHERE person=?",(i.user.id,))
            msg = "تمسح تاريخ عيد الميلاد."
        await i.response.send_message(msg,ephemeral=True)


def squad_view():
    view = discord.ui.View(timeout=None)
    for index,name in enumerate(GAMES):
        view.add_item(discord.ui.Button(label=name,custom_id=f"l7_game_{index}",row=index//3,style=discord.ButtonStyle.primary))
    for action,name in (("leave","خرج من اللائحة"),("stats","📊 إحصائياتي"),("rep","🤝 شكر عضو"),("birth","🎂 عيد ميلادي")):
        view.add_item(discord.ui.Button(label=name,custom_id="l7_"+action,row=2))
    return view


class GameButtons(discord.ui.View):
    def __init__(self, cog, data):
        super().__init__(timeout=None)
        self.cog = cog
        for rid, name in data:
            button = discord.ui.Button(label=name, style=discord.ButtonStyle.secondary,
                                       custom_id=f"l3:game:{rid}")
            async def toggle(i, rid=rid, name=name):
                from community_premium import admitted, paused, basic_role, answer
                if i.guild_id != L3_ID or i.user.bot or i.message.id != cog.get("game_picker_v1"):
                    return await answer(i, "Unavailable.")
                await i.response.defer(ephemeral=True)
                async with cog.bot.locks[("role-menu", L3_ID, i.user.id)]:
                    if not admitted(cog.bot, i.user) or paused(cog.bot, L3_ID):
                        return await answer(i, "Check verification or try again later.")
                    role = i.guild.get_role(rid)
                    if not role or role.name != name or role.permissions.value or not basic_role(cog.bot, i.guild, role):
                        return await answer(i, "Role unavailable. Contact staff.")
                    try:
                        member = await i.guild.fetch_member(i.user.id)
                        remove = role in member.roles
                        change = member.remove_roles if remove else member.add_roles
                        await change(role, reason="L3CHRAN game choice")
                    except discord.HTTPException:
                        return await answer(i, "Discord could not update this role. Please retry.")
                    await answer(i, ("➖ Rôle retiré • " if remove else "✅ Rôle ajouté • ") + name)
            button.callback = toggle
            self.add_item(button)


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
        self.down_since = None
        self.store.run("CREATE TABLE IF NOT EXISTS l3_streak(person INTEGER PRIMARY KEY,day TEXT,n INTEGER)")
        self.store.run("CREATE TABLE IF NOT EXISTS l3_quiz(day TEXT,person INTEGER,PRIMARY KEY(day,person))")
        if not self.get("v6_start"):
            today = datetime.now(PARIS).date()
            self.put("season_launch",today.isoformat())
            self.put("v6_start",(today+timedelta(days=1)).isoformat())
            self.put("v6_week",(today-timedelta(days=today.weekday())).isoformat())
            self.put("season",today.replace(day=1).isoformat())
        self.settle_today()
        self.init_social()
        if self.get("game_buttons_v2"):
            self.bot.add_view(GameButtons(self, self.get("game_buttons_v2")), message_id=self.get("game_picker_v1"))
        self.room_lock = asyncio.Lock()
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

            self.record_day(db,person,day)
            self.pay_missions(db, day, person)

    def overview9(self,guild,today):
        start=today-timedelta(days=6)
        rows=self.store.all("""SELECT day,COUNT(DISTINCT person) people,
            SUM(CASE WHEN kind='chat' THEN total ELSE 0 END) chat,
            SUM(CASE WHEN kind='voice' THEN total ELSE 0 END) voice
            FROM l3_activity WHERE day BETWEEN ? AND ? GROUP BY day""",(start.isoformat(),today.isoformat()))
        by_day={r['day']:r for r in rows}
        series=[]
        for i in range(7):
            day=(start+timedelta(days=i)).isoformat()
            series.append(by_day.get(day,dict(day=day,people=0,chat=0,voice=0)))
        active=self.store.one("SELECT COUNT(DISTINCT person) n FROM l3_activity WHERE day BETWEEN ? AND ?",(start.isoformat(),today.isoformat()))['n']
        humans=sum(not m.bot for m in guild.members)
        activity=5*len(rows)+min(15,round(15*active/max(1,humans)))
        backup=self.store.one("SELECT MAX(created) t FROM community_backups WHERE guild=? AND kind='automatic'",(L3_ID,))['t']
        status=getattr(self.bot,'_guard_status',None)
        cfg=self.store.config(L3_ID)
        checks={'ربط البوتين':bool(status and status[0]),'سجل الإدارة':guild.me.guild_permissions.view_audit_log,
                'الحماية':bool(cfg['security_enabled']),'احتواء التخريب':bool(cfg['anti_nuke_enforce']),
                'نسخة تلقائية آخر 25 ساعة':bool(backup and time.time()-backup<=90000)}
        security=10*sum(checks.values())
        return dict(series=series,activity=activity,security=security,total=activity+security,checks=checks,
                    active=active,humans=humans,diagnosed=self.get('diagnosed9'))

    @staticmethod
    def goal9(day):
        # Additional goals only. Keep the two original daily challenges.
        return ((7,0),(3,1),(0,3),(8,0),(2,2),(4,1),(6,2))[datetime.fromisoformat(day).weekday()]

    def bonus9(self,day,counts):
        a,b=self.goal9(day)
        parts=[]
        if a: parts.append(f"💬 {min(counts.get('chat',0),a)}/{a}")
        if b: parts.append(f"🎙️ {min(counts.get('voice',0),b)}/{b}")
        return " + ".join(parts)

    def pay_missions(self, db, day, person):
        counts = dict(db.execute("SELECT kind,total FROM l3_activity WHERE day=? AND person=?", (day,person)).fetchall())
        chat, voice = counts.get("chat",0)>=5, counts.get("voice",0)>=2
        due = 10*chat + 10*voice + 15*(chat and voice)
        a,b=self.goal9(day)
        if counts.get("chat",0)>=a and counts.get("voice",0)>=b:
            due+=10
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
                self.record_day(db,row[0],day)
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
        card = discord.Embed(title="🎯 تحديات اليوم • 45 Coins",colour=0x9B75FF,
            description="💬 جمع 5 نقاط فالشات العام • **+10**\nكل 30 ثانية كتتحسب رسالة وحدة.\n\n🎙️ دخل لـ Earth أو AI Voice جوج مرات بفارق 10 دقايق على الأقل • **+10**\n\n🏆 كمّل بجوج • **+15** زيادة\nالمكافآت كتوصل بوحدها. شوف الرصيد فـ /wallet")
        card.add_field(name="⭐ تحدّي متبدّل • +10 Coins",value=self.bonus9(day,{}),inline=False)
        card.add_field(name="🔥 الستريك والموسم",value="كل 7 أيام متتابعة ديال النشاط • +30 Coins\nالموسم الشهري • حتى 5 نقط شات و4 فوكال فالنهار. جوائز الثلاثة اللولين 150، 100 و50 Coins. فالتعادل الأولوية لأيام النشاط ثم الحساب الأقدم.",inline=False)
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

    def record_day(self, db, person, day):
        row = db.execute("SELECT day,n FROM l3_streak WHERE person=?", (person,)).fetchone()
        if row and row[0]>=day:
            return
        prev = (datetime.fromisoformat(day)-timedelta(days=1)).date().isoformat()
        n = row[1]+1 if row and row[0]==prev else 1
        db.execute("INSERT OR REPLACE INTO l3_streak VALUES(?,?,?)",(person,day,n))
        if n%7==0:
            db.execute("UPDATE cosmetic_wallet SET credits=credits+30 WHERE guild=? AND user=?",(L3_ID,person))

    def standings(self, guild, start, end):
        rows = self.store.all("""SELECT person,SUM(CASE WHEN kind='chat' THEN MIN(total,5)
            ELSE 2*MIN(total,2) END) score, COUNT(DISTINCT day) days FROM l3_activity
            WHERE day>=? AND day<? GROUP BY person ORDER BY score DESC,days DESC,person""",(start,end))
        return [(m,r["score"]) for r in rows if (m:=guild.get_member(r["person"])) and not m.bot]

    async def season(self,guild,now):
        month = now.date().replace(day=1)
        key = month.isoformat()
        previous = self.get("season")
        if not previous:
            self.put("season",key)
            return
        if key<=previous or now.hour<10:
            return
        hall = guild.get_channel(self.get("hall",0))
        if not hall or not public_access(self.bot,guild,hall):
            return
        start = (month-timedelta(days=1)).replace(day=1).isoformat()
        first = max(start,self.get("season_launch",start))
        winners = self.get("podium:"+start)
        if winners is None:
            winners = [[m.id,score,prize] for (m,score),prize in zip(self.standings(guild,first,key),(150,100,50))]
            with self.store.db as db:
                for person,score,prize in winners:
                    db.execute("INSERT OR IGNORE INTO cosmetic_wallet(guild,user,credits) VALUES(?,?,?)",(L3_ID,person,STARTER_CREDITS))
                    db.execute("UPDATE cosmetic_wallet SET credits=credits+? WHERE guild=? AND user=?",(prize,L3_ID,person))
                db.execute("INSERT INTO l3_state VALUES(?,?)",("podium:"+start,json.dumps(winners)))
        if winners:
            card = discord.Embed(title=f"🏆 أبطال الموسم • {start[:7]}",colour=0xFFBE47)
            for i,(person,score,prize) in enumerate(winners):
                member = guild.get_member(person)
                name = discord.utils.escape_markdown(member.name) if member else "عضو سابق"
                card.add_field(name=("🥇","🥈","🥉")[i]+" "+name,value=f"{score} نقطة • +{prize} Coins",inline=False)
            await hall.send(embed=card,allowed_mentions=discord.AllowedMentions.none())
        self.put("season",key)

    async def owner_note(self,guild,body):
        try:
            owner = guild.owner or await self.bot.fetch_user(guild.owner_id)
            await owner.send(body,allowed_mentions=discord.AllowedMentions.none())
            return True
        except discord.HTTPException:
            log.warning("L3 owner DM unavailable")
            return False

    async def health(self,guild,now):
        status = getattr(self.bot,"_guard_status",None)
        if status:
            if status[0]:
                self.down_since = None
                if self.get("guard_warned") and now.minute%5==0 and await self.owner_note(guild,"✅ L3CHRAN • رجع الاتصال مع بوت المراقبة."):
                    self.put("guard_warned",False)
            elif self.down_since is None:
                self.down_since = time.monotonic()
            elif time.monotonic()-self.down_since>=240 and not self.get("guard_warned") and now.minute%5==0:
                if await self.owner_note(guild,"⚠️ L3CHRAN • تقطع الاتصال مع بوت المراقبة لأكثر من 4 دقايق. راجع الخدمة والربط فـ Railway."):
                    self.put("guard_warned",True)
        monday = now.date()-timedelta(days=now.weekday())
        week = monday.isoformat()
        if self.get("health_week")==week or now.hour<10 or now.minute!=0:
            return
        end = datetime.fromisoformat(week).replace(tzinfo=PARIS)
        start = end-timedelta(days=7)
        alerts = self.store.one("SELECT COUNT(*) n FROM events WHERE guild=? AND kind LIKE 'Security %' AND at>=? AND at<?",
                                (L3_ID,start.timestamp(),end.timestamp()))["n"]
        backup = self.store.one("SELECT MAX(created) t FROM community_backups WHERE guild=? AND kind='automatic'",(L3_ID,))["t"]
        quiet = []
        for c in guild.text_channels:
            if c.name not in CHAT_NAMES or not public_access(self.bot,guild,c) or c.created_at>now-timedelta(days=7):
                continue
            try:
                recent = [m async for m in c.history(limit=1,after=now-timedelta(days=7))]
                if not recent:
                    quiet.append(c.mention)
            except discord.HTTPException:
                continue
        p = guild.me.guild_permissions
        checks = [("سجل الإدارة",p.view_audit_log),("تسيير الرولات",p.manage_roles),
                  ("المراقبة",self.store.config(L3_ID)["security_enabled"]),("الربط",bool(status and status[0]))]
        report = [f"🛡️ **L3CHRAN • تقرير المالك** {start.date()} — {(end-timedelta(days=1)).date()}",
                  f"التنبيهات الأمنية فالسجل المتاح • {alerts}",
                  "آخر نسخة تلقائية • "+(f"<t:{int(backup)}:R>" if backup else "ما لقيناش نسخة"),
                  " · ".join(("✅ " if ok else "⚠️ ")+label for label,ok in checks)]
        if not backup or time.time()-backup>90000:
            report.append("⚠️ راجع النسخ التلقائي واستعمل /backup_list.")
        if quiet:
            report.append("قنوات عامة بلا رسائل آخر 7 أيام • "+" ".join(quiet[:6]))
            report.append("اقتراح • جرّب تحدي أو تصويت فـ "+quiet[0]+" قبل ما تفكر تجمعها مع قناة أخرى.")
        else:
            report.append("ما لقيتش قناة ساكتة فالقنوات العامة اللي قدرت نراجع.")
        points = {r["kind"]:r["n"] for r in self.store.all("SELECT kind,SUM(total) n FROM l3_activity WHERE day>=? AND day<? GROUP BY kind",(start.date().isoformat(),week))}
        if points.get("chat",0) and not points.get("voice",0):
            report.append("كاين شات وبلا نقط فالفوكال. جرّب سهرة قصيرة فـ Earth.")
        elif points.get("voice",0) and not points.get("chat",0):
            report.append("النشاط كلو فالفوكال. جرّب مسابقة لأحسن كليب فالشات.")
        elif not points:
            report.append("ما تسجلاتش نقط. تأكد من أسماء القنوات العامة والوصول ليها.")
        score=self.overview9(guild,now.date())
        report.append(f"📊 آخر 7 أيام • {score['total']}/100 • النشاط {score['activity']}/50 • مؤشرات الحماية {score['security']}/50")
        report.append("التفاصيل • https://tov4r-bot-production.up.railway.app/l3")
        if await self.owner_note(guild,"\n".join(report)):
            self.put("health_week",week)

    async def roundup(self,guild,now):
        monday = now.date()-timedelta(days=now.weekday())
        week = monday.isoformat()
        if self.get("v6_week")==week or now.hour<10:
            return
        news = guild.get_channel(L3_NEWS)
        if not news or not public_access(self.bot,guild,news):
            return
        start = (monday-timedelta(days=7)).isoformat()
        prior = (monday-timedelta(days=14)).isoformat()
        def totals(a,b):
            return self.store.one("""SELECT COUNT(DISTINCT person) members,
                COALESCE(SUM(CASE WHEN kind='chat' THEN total ELSE 0 END),0) chat,
                COALESCE(SUM(CASE WHEN kind='voice' THEN total ELSE 0 END),0) voice
                FROM l3_activity WHERE day>=? AND day<?""",(a,b))
        current = totals(start,week)
        if current["members"]:
            compare = self.get("v6_start") <= prior
            old = totals(prior,start) if compare else None
            title = "الميكرو خدا العطلة والشات شدّ الخدمة 😂" if current["chat"] and not current["voice"] else "العشران فالأرقام 🎙️"
            card = discord.Embed(title=title,colour=0xEF4262)
            card.set_author(name="L3CHRAN MAGAZINE • "+start+" / "+(monday-timedelta(days=1)).isoformat())
            for key,label in (("members","نشيطين"),("chat","نقط الشات"),("voice","نقط الفوكال")):
                delta = f" ({current[key]-old[key]:+d})" if old else ""
                card.add_field(name=label,value=str(current[key])+delta)
            result = self.get("last_game",{})
            if start <= result.get("day","") < week:
                card.add_field(name="🎮 لعبة الأحد",value=f"{result['game']} • {result['votes']} صوت فالاقتراع",inline=False)
            leaders = self.standings(guild,start,week)
            if leaders:
                best,score = leaders[0]
                card.add_field(name="🌟 عضو الأسبوع",value=f"@{discord.utils.escape_markdown(best.name)} • {score} نقطة منافسة",inline=False)
            awards=[]
            for kind,label in (("chat","⌨️ الكلافيي اللي ما كينعسش"),("voice","🎙️ راديو العشران")):
                for r in self.store.all("SELECT person,SUM(total) n FROM l3_activity WHERE day>=? AND day<? AND kind=? GROUP BY person ORDER BY n DESC,person LIMIT 10",(start,week,kind)):
                    m=guild.get_member(r['person'])
                    if m and not m.bot:
                        awards.append(f"{label} • {m.mention} ({r['n']})")
                        break
            if awards:
                card.add_field(name="😂 جوائز السيمانة",value="\n".join(awards),inline=False)
            card.set_footer(text="الفرق مقارنة بالسيمانة اللي فاتت" if old else "المقارنة منين يتجمعو جوج سيمانات كاملين")
            await send_news(news,card,start,current["chat"],current["voice"])
        self.put("v6_week",week)

    async def quiz(self,guild,now):
        if now.weekday()!=2 or now.hour!=20:
            return
        day = now.date().isoformat()
        if self.get("quiz_day")==day:
            return
        room = guild.get_channel(EVENTS_ID)
        if not room or not public_access(self.bot,guild,room):
            return
        question, choices, answer = quiz_data(day)
        card = discord.Embed(title="⚡ تحدّي الأربعاء • +10 Coins",description=question,colour=0x9B75FF)
        card.set_footer(text="محاولة وحدة لكل عضو • كيسالي مع 21:00 بتوقيت باريس")
        view = discord.ui.View(timeout=None)
        for i,label in enumerate(choices):
            view.add_item(discord.ui.Button(label=label,custom_id=f"l3_quiz_{day}_{i}",style=discord.ButtonStyle.primary))
        msg = await room.send(embed=card,view=view,allowed_mentions=discord.AllowedMentions.none())
        view.stop()
        self.put("quiz_msg",msg.id)
        self.put("quiz_day",day)
        self.store.run("DELETE FROM l3_quiz WHERE day<?",(day,))

    async def answer_quiz(self,i,custom):
        now = datetime.now(PARIS)
        day = now.date().isoformat()
        if (now.hour!=20 or now.weekday()!=2 or not i.message or i.message.id!=self.get("quiz_msg")
                or not re.fullmatch(f"l3_quiz_{day}_[012]",custom) or self.get("frozen",{})):
            return await i.response.send_message("هاد التحدي مسدود.",ephemeral=True)
        _,choices,answer = quiz_data(day)
        correct = int(custom[-1])==answer
        with self.store.db as db:
            first = db.execute("INSERT OR IGNORE INTO l3_quiz VALUES(?,?)",(day,i.user.id)).rowcount
            if first and correct:
                db.execute("INSERT OR IGNORE INTO cosmetic_wallet(guild,user,credits) VALUES(?,?,?)",(L3_ID,i.user.id,STARTER_CREDITS))
                db.execute("UPDATE cosmetic_wallet SET credits=credits+10 WHERE guild=? AND user=?",(L3_ID,i.user.id))
        reply = "جاوبتي من قبل." if not first else ("✅ جواب صحيح • +10 Coins" if correct else "الجواب الصحيح هو "+choices[answer])
        await i.response.send_message(reply,ephemeral=True)

    def init_social(self):
        for schema in (
            "l7_social(person INTEGER PRIMARY KEY,bday TEXT,greeted INTEGER,rep INTEGER DEFAULT 0,wins INTEGER DEFAULT 0)",
            "l7_thanks(day TEXT,giver INTEGER,recipient INTEGER,PRIMARY KEY(day,giver))",
            "l7_team(person INTEGER PRIMARY KEY,game INTEGER,until REAL)",
            "l7_entries(mid INTEGER PRIMARY KEY,kind TEXT,person INTEGER,deadline REAL,closed INTEGER DEFAULT 0)",
            "l7_votes(mid INTEGER,person INTEGER,vote INTEGER,PRIMARY KEY(mid,person))"):
            self.store.run("CREATE TABLE IF NOT EXISTS "+schema)
        if not self.get("social_start"):
            self.put("social_start",time.time())

    def squad_card(self,guild):
        people = [[] for _ in GAMES]
        for r in self.store.all("SELECT * FROM l7_team WHERE until>? ORDER BY until",(time.time(),)):
            member = guild.get_member(r["person"])
            if member and 0<=r["game"]<len(GAMES):
                people[r["game"]].append(member.mention)
        card = discord.Embed(title="🎮 شكون واجد يلعب؟",colour=0x875BFC,description=
            "اختار اللعبة باش يبان اسمك هنا ساعة وحدة. بدّلها أو خرج فوقتما بغيتي. اللائحة كتتحدّث كل دقيقة.\n"
            "🤝 تقدر تشكر عضو واحد فالنهار. 🎂 تسجيل عيد الميلاد اختياري، والتهنئة كتكون علنية فـ News.")
        for name,group in zip(GAMES,people):
            card.add_field(name=name+" • "+str(len(group)),value=" ".join(group[:15])+(f" +{len(group)-15}" if len(group)>15 else "") or "كون أول واحد",inline=False)
        return card

    async def social_rooms(self,guild,now):
        base = next((c for c in guild.text_channels if c.name=="💬・general" and public_access(self.bot,guild,c)),None)
        if not base:
            return
        for key,name,topic in (("team","🎮・squad","اختار اللعبة من لوحة السكواد • Free Fire و CS2 و VALORANT والمزيد"),
                                ("ideas","💡・suggestions","كتب اقتراح واحد فكل ميساج • التصويت مفتوح 72 ساعة")):
            room = guild.get_channel(self.get(key,0))
            if room is None:
                if self.get(key):
                    continue
                room = next((c for c in guild.text_channels if c.name==name),None)
                if not room:
                    room = await guild.create_text_channel(name,category=base.category,overwrites=base.overwrites,topic=topic,reason="L3CHRAN V7 community")
                if not public_access(self.bot,guild,room):
                    continue
                self.put(key,room.id)
                log.info("L3 V7 room %s %s",key,room.id)
        room = guild.get_channel(self.get("team",0))
        if not room or not public_access(self.bot,guild,room):
            return
        self.store.run("DELETE FROM l7_team WHERE until<=?",(time.time(),))
        card = self.squad_card(guild)
        state = [f.value for f in card.fields]
        mid = self.get("team_panel")
        if mid and self.get("team_state")==state and now.minute!=0:
            return
        if mid:
            try:
                if self.get("team_state")!=state:
                    await room.get_partial_message(mid).edit(embed=card,allowed_mentions=discord.AllowedMentions.none())
                else:
                    await room.fetch_message(mid)
                self.put("team_state",state)
                return
            except discord.NotFound:
                pass
        view = squad_view()
        msg = await room.send(embed=card,view=view,allowed_mentions=discord.AllowedMentions.none())
        view.stop()
        self.put("team_panel",msg.id)
        self.put("team_state",state)
        log.info("L3 V7 squad %s",msg.jump_url)

    @commands.Cog.listener()
    async def on_member_remove(self,member):
        if member.guild.id==L3_ID:
            self.store.run("UPDATE l7_social SET bday=NULL WHERE person=?",(member.id,))
            self.store.run("DELETE FROM l7_team WHERE person=?",(member.id,))

    async def social_action(self,i,custom):
        async def reply(msg,**kwargs):
            await i.response.send_message(msg,ephemeral=True,allowed_mentions=discord.AllowedMentions.none(),**kwargs)
        if self.get("frozen",{}) or not public_access(self.bot,i.guild,i.channel):
            return await reply("هاد الخدمة موقوفة مؤقتاً.")
        person = i.user.id
        if custom.startswith("l7_vote_"):
            return await self.ballot(i,custom,reply)
        if i.channel_id!=self.get("team"):
            return
        day = datetime.now(PARIS).date().isoformat()
        if custom=="l7_thanks":
            target = int(i.data["values"][0])
            member = i.guild.get_member(target)
            if not member or member.bot or target==person:
                return await reply("اختار عضو آخر من السيرفر.")
            with self.store.db as db:
                accepted = db.execute("INSERT OR IGNORE INTO l7_thanks VALUES(?,?,?)",(day,person,target)).rowcount
                if accepted:
                    db.execute("INSERT INTO l7_social(person,rep) VALUES(?,1) ON CONFLICT(person) DO UPDATE SET rep=rep+1",(target,))
            return await reply(f"✅ زدنا نقطة شكر لـ {member.mention}." if accepted else "شكرتي شي واحد اليوم، رجع غدا.")
        if not i.message or i.message.id!=self.get("team_panel"):
            return await reply("استعمل اللوحة الجديدة.")
        if custom=="l7_birth":
            return await i.response.send_modal(BirthdayForm(self))
        if custom=="l7_rep":
            view = discord.ui.View(timeout=120)
            view.add_item(discord.ui.UserSelect(custom_id="l7_thanks",placeholder="شكون عاونك؟"))
            return await reply("اختار عضو واحد",view=view)
        if custom=="l7_stats":
            data = self.store.one("SELECT * FROM l7_social WHERE person=?",(person,)) or {}
            activity = self.store.one("SELECT voice_seconds FROM activity WHERE guild=? AND user=?",(L3_ID,person)) or {}
            mins = activity.get("voice_seconds",0)//60
            return await reply(f"🎙️ وقت الفوكال المحسوب • {mins//60} س و {mins%60} د\n🤝 الشكر • {data.get('rep',0)}\n🎬 مرات الفوز • {data.get('wins',0)}\n"+" · ".join(self.achievements(person)))
        if custom=="l7_leave":
            self.store.run("DELETE FROM l7_team WHERE person=?",(person,))
            return await reply("خرجتي من اللائحة. التحديث فالدقيقة الجاية.")
        if re.fullmatch("l7_game_[0-5]",custom):
            game = int(custom[-1])
            self.store.run("INSERT OR REPLACE INTO l7_team VALUES(?,?,?)",(person,game,time.time()+3600))
            return await reply(f"✅ تسجّلتي فـ {GAMES[game]} لساعة. غادي تبان فاللائحة فالدقيقة الجاية.")

    async def ballot(self,i,custom,reply):
        match = re.fullmatch(r"l7_vote_(\d+)_(yes|no|count)",custom)
        if not match:
            return
        mid = int(match[1])
        row = self.store.one("SELECT * FROM l7_entries WHERE mid=?",(mid,))
        if not row or i.channel_id!=self.get(row["kind"]):
            return await reply("سالـى التصويت.")
        if match[2]=="count":
            return await reply(self.vote_text(mid,row["kind"]))
        if row["closed"] or time.time()>=row["deadline"]:
            return await reply("سالـى التصويت.")
        if i.user.id==row["person"]:
            return await reply("مايمكنش تصوّت على المشاركة ديالك.")
        clip = row["kind"]=="clips"
        with self.store.db as db:
            if clip:
                db.execute("DELETE FROM l7_votes WHERE person=? AND mid IN (SELECT mid FROM l7_entries WHERE kind='clips' AND deadline=?)",(i.user.id,row["deadline"]))
            db.execute("INSERT OR REPLACE INTO l7_votes VALUES(?,?,?)",(mid,i.user.id,int(match[2]=="yes")))
        await reply("✅ تسجّل اختيارك. آخر تصويت هو اللي كيتحسب.")

    def vote_text(self,mid,kind):
        r = self.store.one("SELECT COUNT(*) n,COALESCE(SUM(vote),0) y FROM l7_votes WHERE mid=?",(mid,))
        return f"🏆 {r['y']} صوت" if kind=="clips" else f"👍 {r['y']}  ·  👎 {r['n']-r['y']}"

    async def intake(self,guild,now,kind):
        room = guild.get_channel(self.get(kind,0))
        if not room or not public_access(self.bot,guild,room):
            return
        cursor = self.get("cursor_"+kind)
        if cursor and room.last_message_id and room.last_message_id<=cursor:
            return
        after = discord.Object(id=cursor) if cursor else datetime.fromtimestamp(self.get("social_start"),PARIS)
        clip = kind=="clips"
        async for msg in room.history(after=after,oldest_first=True,limit=60):
            if time.time()-msg.created_at.timestamp()<5:
                break
            person = msg.author.id
            valid = (any((a.content_type or "").startswith("video/") for a in msg.attachments) if clip
                     else len(msg.content.strip())>=8 and not msg.reference and not msg.content.startswith((".","/")))
            if (not msg.author.bot and not msg.webhook_id and valid and guild.get_member(person)
                and not self.store.one("SELECT 1 FROM automod_incidents WHERE guild=? AND message=?",(L3_ID,msg.id))
                and not self.store.one("SELECT 1 FROM l7_entries WHERE mid=?",(msg.id,))):
                date = msg.created_at.astimezone(PARIS)
                end = ((date+timedelta(days=7-date.weekday())).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
                       if clip else date.timestamp()+259200)
                limit = 3 if clip else 2
                n = self.store.one("SELECT COUNT(*) n FROM l7_entries WHERE person=? AND kind=? AND closed=0 AND deadline>?",(person,kind,time.time()))["n"]
                if end>time.time() and n<limit:
                    view = discord.ui.View(timeout=None)
                    actions = [("yes","🏆 كليب السيمانة")] if clip else [("yes","👍 مع"),("no","👎 ضد")]
                    for value,label in actions+[("count","النتيجة")]:
                        view.add_item(discord.ui.Button(label=label,custom_id=f"l7_vote_{msg.id}_{value}",style=discord.ButtonStyle.primary if value=="yes" else discord.ButtonStyle.secondary))
                    try:
                        await msg.reply(f"التصويت كيسالي <t:{int(end)}:R>",mention_author=False,view=view,allowed_mentions=discord.AllowedMentions.none())
                    except discord.NotFound:
                        pass
                    else:
                        self.store.run("INSERT OR IGNORE INTO l7_entries VALUES(?,?,?,?,0)",(msg.id,kind,person,end))
                    finally:
                        view.stop()
            self.put("cursor_"+kind,msg.id)

    async def finish_polls(self,guild,now):
        for kind in ("ideas","clips"):
            room = guild.get_channel(self.get(kind,0))
            if not room or not public_access(self.bot,guild,room):
                continue
            rows = self.store.all("""SELECT e.*,COUNT(v.person) n FROM l7_entries e LEFT JOIN l7_votes v ON v.mid=e.mid
                WHERE e.closed=0 AND e.kind=? AND e.deadline<=? GROUP BY e.mid ORDER BY e.deadline,n DESC,e.mid""",(kind,time.time()))
            if kind=="ideas":
                for r in rows[:8]:
                    try:
                        original = await room.fetch_message(r["mid"])
                        await original.reply("تسدّ التصويت • "+self.vote_text(r["mid"],kind)+" • النتيجة استشارية",mention_author=False,allowed_mentions=discord.AllowedMentions.none())
                    except discord.NotFound:
                        pass
                    self.store.run("UPDATE l7_entries SET closed=1 WHERE mid=?",(r["mid"],))
            elif rows and now.hour>=10:
                news = guild.get_channel(L3_NEWS)
                if not news or not public_access(self.bot,guild,news):
                    continue
                deadline = rows[0]["deadline"]
                for r in rows:
                    if r["deadline"]!=deadline or not r["n"]:
                        break
                    m = guild.get_member(r["person"])
                    if not m:
                        continue
                    try:
                        original = await room.fetch_message(r["mid"])
                    except discord.NotFound:
                        continue
                    if not any((a.content_type or "").startswith("video/") for a in original.attachments):
                        continue
                    await news.send(f"🎬 **كليب السيمانة** • {m.mention} ربح بـ **{r['n']}** صوت وخدا بادج 🎞️ Director!\n[تفرج فالكليب]({original.jump_url})",allowed_mentions=discord.AllowedMentions.none())
                    with self.store.db as db:
                        db.execute("INSERT INTO l7_social(person,wins) VALUES(?,1) ON CONFLICT(person) DO UPDATE SET wins=wins+1",(m.id,))
                        db.execute("UPDATE l7_entries SET closed=1 WHERE kind='clips' AND deadline=?",(deadline,))
                    break
                self.store.run("UPDATE l7_entries SET closed=1 WHERE kind='clips' AND deadline=?",(deadline,))

    async def social_daily(self,guild,now):
        if now.hour<10 or now.minute%10:
            return
        self.store.run("DELETE FROM l7_thanks WHERE day<?",(now.date().isoformat(),))
        self.store.run("DELETE FROM l7_entries WHERE closed=1 AND deadline<?",(time.time()-604800,))
        self.store.run("DELETE FROM l7_votes WHERE mid NOT IN (SELECT mid FROM l7_entries)")
        news = guild.get_channel(L3_NEWS)
        if not news or not public_access(self.bot,guild,news):
            return
        dates = [now.strftime("%m-%d")]
        if dates[0]=="02-28" and (now+timedelta(days=1)).month==3:
            dates.append("02-29")
        for date in dates:
            rows = self.store.all("SELECT person FROM l7_social WHERE bday=? AND COALESCE(greeted,0)<?",(date,now.year))
            names = [m.mention for r in rows if (m:=guild.get_member(r["person"]))]
            if names:
                for start in range(0,len(names),40):
                    await news.send("🎂 عيد ميلاد سعيد "+" ".join(names[start:start+40])+"! عام زوين عامر بالضحك والرباح مع العشران 🥳",allowed_mentions=discord.AllowedMentions.none())
                self.store.run("UPDATE l7_social SET greeted=? WHERE bday=?",(now.year,date))
        end = now.date().replace(day=1).isoformat()
        start = (now.date().replace(day=1)-timedelta(days=1)).replace(day=1).isoformat()
        if self.get("recap")==end:
            return
        launch = datetime.fromtimestamp(self.get("social_start"),PARIS).date().isoformat()
        if launch<end:
            start = max(start,launch)
            r = self.store.one("""SELECT COUNT(DISTINCT person) n,COALESCE(SUM(CASE WHEN kind='chat' THEN total ELSE 0 END),0) chat,
              COALESCE(SUM(CASE WHEN kind='voice' THEN total ELSE 0 END),0) voice FROM l3_activity WHERE day>=? AND day<?""",(start,end))
            if r["n"]:
                card = discord.Embed(title="📆 حصيلة الشهر • "+start[:7],description=f"من {start} حتى لآخر الشهر\n👥 {r['n']} عضو نشيط\n💬 {r['chat']} نقطة شات • 🎙️ {r['voice']} نقطة فوكال",colour=0xE45171)
                await send_news(news,card,start[:7],r["chat"],r["voice"])
        self.put("recap",end)

    async def review_newcomers(self,guild,now):
        if not self.store.config(L3_ID)["security_enabled"] or self.get("l7_last_alert",0)>time.time()-1800:
            return
        rows = self.store.all("""SELECT user,COUNT(*) n FROM automod_incidents WHERE guild=? AND dismissed=0 AND at>?
              GROUP BY user HAVING COUNT(*)>=2""",(L3_ID,time.time()-600))
        recent = [m for r in rows if (m:=guild.get_member(r["user"])) and not m.bot and m.joined_at
                  and now-m.joined_at<timedelta(days=1) and now-m.created_at<timedelta(days=14)]
        if len(recent)>=2:
            names = ", ".join(discord.utils.escape_markdown(m.name) for m in recent[:8])
            if await self.owner_note(guild,f"⚠️ L3CHRAN • {names}\nحسابات جديدة، تسجلو على كل واحد جوج مخالفات أو أكثر فـ10 دقايق. راجع السجل، هاد المؤشر بوحدو ما كيأكدش أن الحسابات ديال نفس الشخص."):
                self.put("l7_last_alert",time.time())

    async def social_dispatch(self,guild,now):
        await self.social_rooms(guild,now)
        for key in ("clips","ideas"):
            try:
                await self.intake(guild,now,key)
            except Exception:
                log.exception("L3 V7 intake failed %s",key)
        if self.get("v7_announced") or not self.get("team_panel") or not self.get("ideas"):
            return
        rooms = [guild.get_channel(self.get(k,0)) for k in ("team","ideas","clips")]
        channel = guild.get_channel(1575858535391297566)
        if any(not c or not public_access(self.bot,guild,c) for c in rooms+[channel]):
            return
        team,ideas,clips = rooms
        card = discord.Embed(title="🔥 L3CHRAN V7 • فينكم لاعبين Free Fire؟",colour=0xEF4262,
            description=f"دخل لـ [لوحة السكواد](https://discord.com/channels/{L3_ID}/{team.id}/{self.get('team_panel')}) واختار لعبتك. سميتك كتبان ساعة وتقدر تخرج فوقتما بغيتي. Free Fire حتى هي معانا فالتصويت الجاي ديال الأحد!")
        card.add_field(name="🎬 كليب السيمانة",value=f"طلّع فيديو ديالك مباشرة فـ {clips.mention} (حتى 3 فالسيمانة). صوت واحد لكل عضو، تقدر تبدلو حتى لنص الليل بين الأحد والاثنين. فالتعادل كيسبق الكليب الأقدم. الرابح كياخد 🎞️ Director.",inline=False)
        card.add_field(name="💡 شنو نزيدو؟",value=f"كتب اقتراح فـ {ideas.mention} من 8 حروف على الأقل، بلا Reply. جوج اقتراحات مفتوحين لكل عضو. النتيجة كتخرج بوحدها من بعد 72 ساعة.",inline=False)
        card.add_field(name="🤝 الشكر والبادجات",value=f"فـ {team.mention} تقدر تشكر عضو كل نهار وتشوف وقت الفوكال المحسوب. جمع 5 تشكرات لبادج Helper، ولا 10 سوايع فوكال لبادج Voice Pro. شوفهم فـ `/profile`.",inline=False)
        card.add_field(name="🎂 عيد ميلادك",value="إلا بغيتي تهنئة علنية فـ News، سجّل النهار والشهر بلا العام فلوحة السكواد. باش تلغي صيفط الخانة خاوية.",inline=False)
        card.set_footer(text="L3CHRAN • حصيلة شهرية فـ News • توقيت باريس")
        msg = await channel.send(embed=card,allowed_mentions=discord.AllowedMentions.none())
        self.put("v7_announced",msg.jump_url)
        log.info("L3 V7 announcement %s",msg.jump_url)

    def achievements(self, person):
        totals = self.store.one("SELECT * FROM l3_rewards WHERE person=?", (person,)) or {}
        badges = [label for field, goal, label in MILESTONES if totals.get(field,0) >= goal]
        social = self.store.one("SELECT * FROM l7_social WHERE person=?",(person,)) or {}
        voice = self.store.one("SELECT voice_seconds FROM activity WHERE guild=? AND user=?",(L3_ID,person)) or {}
        if social.get("wins"): badges.append("🎞️ Director")
        if social.get("rep",0)>=5: badges.append("🤝 Helper")
        if voice.get("voice_seconds",0)>=36000: badges.append("🎧 Voice Pro")
        return badges

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if after.channel and before.channel != after.channel:
            self.count(member, after.channel, "voice")
            if member.guild.id == L3_ID and getattr(after.channel.category, "name", "") == "🎮・GAMES" and not member.bot:
                try:
                    await self.game_rooms(member.guild)
                except Exception:
                    log.exception("L3 voice overflow failed")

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

    async def game_rooms(self, guild):
        from community_premium import paused
        if guild.id != L3_ID or guild.unavailable or self.get("frozen", {}) or paused(self.bot, L3_ID):
            return
        async with self.room_lock:
            cats = [c for c in guild.categories if c.name == "🎮・GAMES"]
            if len(cats) != 1:
                return
            cat = cats[0]
            plan = (("ඞ・Among Us", 2, 15), ("🔥・Free Fire", 2, 4), ("🎯・Valorant", 1, 5),
                    ("💣・CS2", 1, 5), ("⛏️・Minecraft", 1, 0))
            now = time.time()
            for title, count, cap in plan:
                names = [f"{title} {n+1}" if count > 1 else title for n in range(count)]
                base = [v for v in cat.voice_channels if v.name in names]
                if sorted(v.name for v in base) != sorted(names):
                    continue
                if not all(public_access(self.bot, guild, v) for v in base):
                    continue
                for v in base:
                    key = f"voice_limit_{v.id}"
                    if not self.get(key):
                        if not v.user_limit and cap and len(v.members) <= cap:
                            await v.edit(user_limit=cap, reason="L3 game party size")
                        self.put(key, True)
                key = "overflow_" + title
                tracked = self.get(key, {})
                extras = []
                for sid, record in list(tracked.items()):
                    room = guild.get_channel(int(sid))
                    if room is None and now - record["created"] < 60:
                        return
                    if not room or room.category_id != cat.id or room.name != record["name"]:
                        tracked.pop(sid)
                        self.put(key, tracked)
                    else:
                        extras.append(room)
                free = [v for v in base + extras if not v.members]
                # Always keep one spare lobby, with at most three overflow rooms per game.
                if not free and len(extras) < 3 and all(any(not m.bot for m in v.members) for v in base + extras):
                    used = {v.name for v in cat.voice_channels}
                    label = next((f"{title} {n}" for n in range(count+1, count+5) if f"{title} {n}" not in used), None)
                    if label:
                        new = await guild.create_voice_channel(label, category=cat, overwrites=base[0].overwrites,
                            user_limit=base[0].user_limit or cap, reason="L3 extra game lobby")
                        tracked[str(new.id)] = {"name":label,"created":now}
                        self.put(key, tracked)
                for room in extras:
                    sid = str(room.id)
                    record = tracked[sid]
                    if room.members or len(free) < 2:
                        if record.pop("idle", None) is not None:
                            self.put(key, tracked)
                    elif "idle" not in record:
                        record["idle"] = now
                        self.put(key, tracked)
                    elif now-record["idle"] >= 120 and not room.members and any(v.id != room.id and not v.members for v in free):
                        await room.delete(reason="L3 empty extra game lobby")
                        free.remove(room)
                        tracked.pop(sid)
                        self.put(key, tracked)

    async def voice_lounges(self, guild):
        if guild.id != L3_ID or self.get("lounges_v1"):
            return
        bases = [v for v in guild.voice_channels if v.name == "🌍・Earth" and v.category and v.category.name == "🔊・TOV4R • VOICE"]
        if len(bases) != 1 or not public_access(self.bot, guild, bases[0]):
            return
        base = bases[0]
        for name, cap in (("👥・Duo",2),("🔺・Trio",3),("🎮・Squad",4),("🎬・Movie Night",0),("🎧・Music Lounge",0),("💤・AFK",0)):
            if not any(v.name == name for v in guild.voice_channels) and not self.get("lounge_"+name):
                room = await guild.create_voice_channel(name,category=base.category,overwrites=base.overwrites,
                    user_limit=cap,reason="L3 community voice lounges")
                self.put("lounge_"+name,room.id)
        self.put("lounges_v1",True)

    async def game_choices(self, guild):
        """Install the fixed L3 game picker once, without changing the general roles menu."""
        from community_premium import basic_role, paused
        if guild.id != L3_ID or self.get("game_buttons_v2") or paused(self.bot, guild.id):
            return
        channel = guild.get_channel(1575859782395363338)
        if not channel or channel.name != "⚡・roles":
            return
        names = ("ඞ・Among Us", "🔥・Free Fire", "🎯・Valorant", "💣・CS2", "⛏️・Minecraft")
        data = []
        for name in names:
            matches = [r for r in guild.roles if r.name == name]
            if len(matches) != 1 or matches[0].permissions.value or not basic_role(self.bot, guild, matches[0]):
                log.warning("L3 picker unavailable for %s", name)
                return
            data.append((matches[0].id, name))
        title = "🎮・L3CHRAN | Game Roles"
        msg = None
        async for post in channel.history(limit=100):
            if post.author.id == self.bot.user.id and post.embeds and post.embeds[0].title == title:
                msg = post
                break
        if self.get("game_picker_v1") and not msg:
            return
        view = GameButtons(self, data)
        embed = discord.Embed(title=title, colour=0xe63a52,
            description="كليكي على اللعبة باش تاخد الرول ديالها، وعاود كليكي باش تحيدو.\n\n"
                        "Un clic pour ajouter le rôle, un autre pour le retirer. Tu peux choisir plusieurs jeux.")
        if msg is None:
            msg = await channel.send(embed=embed, view=view, silent=True)
        else:
            await msg.edit(embed=embed, view=view)
        self.put("game_picker_v1", msg.id)
        self.put("game_buttons_v2", data)
        self.store.run("DELETE FROM community_role_menus WHERE message=? AND guild=?", (msg.id,guild.id))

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
        if interaction.guild_id==L3_ID and interaction.type==discord.InteractionType.component and not interaction.user.bot:
            key = (interaction.data or {}).get("custom_id","")
            if key.startswith("l7_"):
                await self.social_action(interaction,key)
                return
        if (interaction.guild_id == L3_ID and interaction.channel_id == L3_NEWS
                and (interaction.data or {}).get("custom_id")=="l3_my_day"):
            args = (datetime.now(PARIS).date().isoformat(),interaction.user.id)
            counts = {r["kind"]:r["total"] for r in self.store.all("SELECT kind,total FROM l3_activity WHERE day=? AND person=?",args)}
            streak = self.store.one("SELECT n FROM l3_streak WHERE day=? AND person=?",args)
            score = self.store.one("""SELECT COALESCE(SUM(CASE WHEN kind='chat' THEN MIN(total,5) ELSE 2*MIN(total,2) END),0) n
                FROM l3_activity WHERE day>=? AND day<=? AND person=?""",(max(args[0][:7]+"-01",self.get("season_launch","")),*args))
            reward = self.store.one("SELECT paid FROM l3_missions WHERE day=? AND person=?",args)
            await interaction.response.send_message(
                f"🎯 تقدّمك اليوم\n💬 الشات {min(5,counts.get('chat',0))}/5\n🎙️ الفوكال {min(2,counts.get('voice',0))}/2\n🪙 ربحتي {reward['paid'] if reward else 0}/45 Coins من التحديات\n⭐ بونيس اليوم +10 • {self.bonus9(args[0],counts)}\n🔥 الستريك حتى اليوم • {streak['n'] if streak else 0}\n🏆 نقط الموسم • {score['n']}",ephemeral=True)
            return
        if interaction.guild_id != L3_ID or interaction.channel_id != EVENTS_ID:
            return
        custom = (interaction.data or {}).get("custom_id", "")
        if custom.startswith("l3_quiz_") and not interaction.user.bot:
            await self.answer_quiz(interaction,custom)
            return
        if not re.fullmatch(r"l3_vote_[0123]", custom) or not interaction.message or interaction.user.bot:
            return
        poll = self.get("poll", {})
        if interaction.message.id != poll.get("message") or time.time() >= poll["close"]:
            await interaction.response.send_message("هاد التصويت تسدّ.", ephemeral=True)
            return
        choice = int(custom[-1])
        if choice>=len(poll["games"]): return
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
            scores = [votes.count(i) for i in range(len(poll["games"]))]
            winner = poll["games"][scores.index(max(scores))]
            title = "🏆 نتيجة التصويت" if votes else "🎮 اختيار تلقائي • ما تسجّل حتى صوت"
            results = "\n".join(f"{game} • {score}" for game, score in zip(poll["games"], scores))
            card = discord.Embed(title=title, description=f"**{winner}** · <t:{stamp}:F>\n\n{results}", colour=0xFFBC42)
            await channel.send(embed=card, allowed_mentions=discord.AllowedMentions.none())
            self.put("last_game",{"day":start.date().isoformat(),"game":winner,"votes":len(votes)})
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
                    "input":f"Chat points {chat}, voice points {voice}, tournament signups {len(self.get('cup8',{}).get('p',[]))}. Use playful gaming commentary."})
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
            insight=self.bot.arena.insight() if hasattr(self.bot,'arena') else ''
            if self.get("daily_dm") != day and await self.bot.guard_send(L3_ID,{"alert":("حصيلة اليوم • "+text+"\n"+insight)[:190]}):
                self.put("daily_dm",day)
            if chat or voice:
                channel = guild.get_channel(L3_NEWS)
                if not channel or not public_access(self.bot,guild,channel):
                    return
                card = discord.Embed(title=await self.headline(chat,voice),description=text,colour=0x875BFC)
                cup=self.get("cup8",{})
                if cup and not cup.get("done"):
                    card.add_field(name="🏆 "+cup["game"],value=f"{len(cup['p'])}/8 فالبطولة • <#{EVENTS_ID}>")
                entrants=self.store.one("SELECT COUNT(*) n FROM l7_entries WHERE kind='clips' AND closed=0")["n"]
                if entrants:
                    card.add_field(name="🎬 كليبات التصويت",value=str(entrants))
                card.set_author(name="L3CHRAN NEWS • حصيلة النهار")
                card.set_footer(text="نقطة كل 30 ثانية للشات وكل 10 دقايق لدخول الفوكال")
                await send_news(channel,card,day,chat,voice)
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
            self.store.run("DELETE FROM l3_activity WHERE day<?",((monday-timedelta(days=65)).isoformat(),))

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

    async def publish_updates(self, guild, now):
        # Register member-facing changes here. Never relay raw logs or private reports.
        updates = (
            ("v56_rewards",1575858535391297566,"🏆 الموسم ديال العشران بدا!",
             f"شكون غادي يطلع للبوديوم هاد الشهر؟ 🥇 **150 Coins**  🥈 **100 Coins**  🥉 **50 Coins**\n"
             "كل نهار تقدر تجمع حتى **9 نقط** للموسم، 5 من الشات و4 من الفوكال. فالتعادل كيسبق اللي شارك فأيام أكثر، ومن بعد الحساب الأقدم.",
             (("🎯 تحديات كل نهار",f"مع 10:00 فـ <#{L3_NEWS}>، ضغط على **شوف تقدّمي اليوم** باش تشوف النقط ديالك بوحدك.\n"
               "💬 5 نقط فالشات العام = **10 Coins** (رسالة كل 30 ثانية)\n"
               "🎙️ جوج دخولات لـ Earth ولا AI Voice بفارق 10 دقايق على الأقل = **10 Coins**\n"
               "كمّل بجوج وزيد **15 Coins**، المجموع **35 Coins** فالنهار!"),
              ("🔥 الستريك","شارك كل نهار فالشات ولا الفوكال العام. كل 7 أيام متتابعة كتربح **30 Coins** زيادة."),
              ("⚡ تحدّي الأربعاء",f"من 20:00 حتى 21:00 فـ <#{EVENTS_ID}>. عندك محاولة وحدة، والجواب الصحيح كيربّحك **10 Coins**."),
              ("🪙 المكافآت كتوصلك بوحدها","شوف رصيدك بـ `/wallet` وبدّل اللوك ديالك بـ `/shop`."))),
            ("v56_news",L3_NEWS,"📰 شنو تبدّل فـ L3CHRAN NEWS؟",
             "الشات ولا الميكرو، شكون غادي يربح هاد السيمانة؟ 👀",
             (("🌙 حصيلة النهار","مع 22:00، إلا كان نشاط، غادي تشوفو نقط الشات والفوكال فصورة وحدة."),
              ("🌟 عضو الأسبوع","كل اثنين مع 10:00 كنعلنو على نجم السيمانة اللي فاتت حسب نقط المنافسة، ومعاه حصيلة النشاط ولعبة الأحد إلا كانت. المقارنة كتبدا منين يتجمعو جوج سيمانات كاملين."),
              ("💬 إلا سكت الشات","من بعد 3 سوايع ديال السكوت، البوت يقدر يطرح سؤال فـ general بين 12:00 و21:00، مرة وحدة فالنهار وبلا منشن."),
              ("🛡️ تنظيم السيرفر","زدنا متابعة النشاط وتقارير خاصة بالإدارة. إلا لاحظتو شي مشكل بلّغو الستاف.")))
        )
        for tag,cid,title,body,fields in updates:
            key = "public_update:"+tag
            previous = self.get(key)
            if isinstance(previous,str):
                continue
            room = guild.get_channel(cid)
            if not room or not public_access(self.bot,guild,room):
                continue
            marker = "L3CHRAN • V5 + V6 • توقيت باريس • "+("ANNONCE" if cid!=L3_NEWS else "NEWS")
            try:
                if previous:
                    if time.time()-previous < 300:
                        continue
                    found = await anext((msg async for msg in room.history(limit=50)
                                  if msg.author.id==self.bot.user.id and any(e.footer.text==marker and e.title==title for e in msg.embeds)),None)
                    if found:
                        self.put(key,found.jump_url)
                        log.info("L3 update confirmed %s",found.jump_url)
                        continue
                card = discord.Embed(title=title,description=body,colour=0xEF4262 if cid==L3_NEWS else 0x875BFC)
                for name,value in fields:
                    card.add_field(name=name,value=value,inline=False)
                card.set_footer(text=marker)
                self.put(key,time.time())
                sent = await room.send(embed=card,allowed_mentions=discord.AllowedMentions.none())
                self.put(key,sent.jump_url)
                log.info("L3 update delivered %s",sent.jump_url)
            except discord.HTTPException:
                log.exception("L3 update delivery failed %s",tag)

    @tasks.loop(minutes=1)
    async def tick(self):
        guild = self.bot.get_guild(L3_ID)
        if not guild or guild.unavailable:
            return
        try:
            async with self.lock:
                try:
                    await self.review_newcomers(guild,datetime.now(PARIS))
                    await self.health(guild,datetime.now(PARIS))
                except Exception:
                    log.exception("L3 health check failed")
                if not self.get("frozen",{}):
                    try:
                        await self.game_choices(guild)
                    except Exception:
                        log.exception("L3 game picker setup failed")
                if not self.get("frozen",{}):
                    try:
                        await self.game_rooms(guild)
                        await self.voice_lounges(guild)
                    except Exception:
                        log.exception("L3 voice setup failed")
                await self.setup_rooms(guild)
                await self.announce_v4(guild)
                now = datetime.now(PARIS)
                try:
                    if not self.get("frozen",{}): await self.weekly_event(guild,now)
                except Exception:
                    log.exception("L3 event update failed")
                if not self.get("frozen",{}):
                    for action in (self.social_dispatch,self.finish_polls,self.social_daily,self.publish_updates,self.daily_board,self.revive,self.season,self.roundup,self.quiz):
                        try:
                            await action(guild,now)
                        except Exception:
                            log.exception("L3 %s failed",action.__name__)
                if not self.get("frozen",{}):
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

