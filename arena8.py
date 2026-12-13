"""L3CHRAN member hub. Public gameplay only, no management commands."""
import asyncio, time, io, secrets, logging, re
from datetime import datetime, timedelta
import discord
from discord.ext import commands, tasks
from verification_gate import admitted, public_access
from l3_community import L3_ID as ID, L3_NEWS, PARIS, EVENTS_ID, GAMES
from store import level
from PIL import Image, ImageFont, ImageDraw, ImageOps

log=logging.getLogger('tov4r.arena')
NONE=discord.AllowedMentions.none()
SLOT=2700
ROTATION=('Free Fire','CS2','VALORANT')

ITEMS={
    'Aurora':('bg',80,'#073e43'),'Sunset':('bg',80,'#54162d'),'Glacier':('bg',80,'#102d61'),
    'Captain':('title',50,''),'Playmaker':('title',50,''),'MVP':('title',50,'')}

def rank9(w):
    return next(name for n,name in [(20,'Legend'),(12,'Diamond'),(6,'Gold'),(3,'Silver'),(0,'Bronze')] if w>=n)

def picture(data,name,stats,styles=None,ranked=None):
    styles=styles or {}
    im=Image.new('RGB',(960,340),ITEMS.get(styles.get('bg'),(0,0,'#181129'))[2])
    d=ImageDraw.Draw(im)
    for k in range(9):
        x=740+k*23
        d.line((x,340,x+155,0),fill=(87+17*k,38,96+11*k),width=10)
    d.rounded_rectangle((24,23,935,316),radius=30,outline='#8c699b',width=2)
    d.ellipse((54,66,262,274),fill='#ff536e')
    if data:
        mask=Image.new('L',(196,196),0)
        ImageDraw.Draw(mask).ellipse((0,0,195,195),fill=255)
        im.paste(ImageOps.fit(Image.open(io.BytesIO(data)).convert('RGB'),mask.size),(60,72),mask)
    def line(y,t,size,color):
        while size>18 and d.textlength(t,font=ImageFont.load_default(size=size))>600:
            size-=2
        d.text((300,y),t,font=ImageFont.load_default(size=size),fill=color)
    line(55,'L3CHRAN    /    '+((styles.get('title','PLAYER')+'   /   '+(ranked or 'Bronze')) if stats else 'WELCOME'),24,'#ff8095')
    line(107,'@'+name,48,'white')
    if stats:
        lv,rank,mins,rep=stats
        line(185,f'LEVEL {lv}    /    XP RANK #{rank}',30,'#c4abff')
        line(238,f'VOICE  {mins//60}h {mins%60:02}m      REP  {rep}',23,'white')
    else:
        line(202,'Welcome to the squad!',32,'#d4bdf9')
    out=io.BytesIO()
    im.save(out,format='PNG')
    out.seek(0)
    return out

def view(items):
    if not items: return None
    v=discord.ui.View(timeout=None)
    for n,(key,label) in enumerate(items):
        v.add_item(discord.ui.Button(label=label,custom_id='v8_'+key,row=n//3,
                   style=discord.ButtonStyle.primary if n%3==0 else discord.ButtonStyle.secondary))
    return v

def next_start(now):
    date=now.date()+timedelta(days=(5-now.weekday())%7)
    start=datetime(date.year,date.month,date.day,20,tzinfo=PARIS)
    if now>=start+timedelta(seconds=3*SLOT): start+=timedelta(days=7)
    return int(start.timestamp())

def schedule(c):
    p=c['p']
    teams=[p[i:i+2] for i in range(0,len(p)-1,2)]
    rounds={2:[[(0,1)]],3:[[(0,1)],[(1,2)],[(2,0)]],
            4:[[(0,1),(2,3)],[(0,2),(1,3)],[(0,3),(1,2)]]}
    c['teams']=teams
    c['matches']=[dict(pair=pair,at=c['start']+n*SLOT,reports={}) for n,row in enumerate(rounds.get(len(teams),[])) for pair in row]

def scores(c):
    points=[0]*len(c['teams'])
    for match in c['matches']:
        if 'winner' in match: points[match['winner']]+=3
    return points

def play(c,uid,key,ts):
    if c.get('done'): return 'سالـت البطولة.'
    if key in ('enter','cancel'):
        if ts>=c['start']: return 'تسد التسجيل.'
        if key=='cancel':
            if uid in c['p']: c['p'].remove(uid)
            return 'تلغى التسجيل.'
        if uid in c['p']: return 'راك مسجّل.'
        if len(c['p'])>=8: return 'التسجيل عامر.'
        c['p'].append(uid)
        return 'تسجلتي ✅ الترتيب كيتحدّث كل دقيقة.'
    pick=int(key[-1])
    for m in c.get('matches',[]):
        if not (m['at']<=ts<m['at']+SLOT and 'winner' not in m and pick in m['pair']): continue
        if uid not in [c['teams'][j][0] for j in m['pair']]: continue
        m['reports'][str(uid)]=pick
        if len(m['reports'])==2 and len(set(m['reports'].values()))==1:
            m['winner']=pick
            return '✅ بجوج الكابتنات أكّدو النتيجة.'
        return 'تسجّل اختيارك. إلا مختلفين عاودو اختارو نفس الرابح قبل نهاية الجولة.'
    return 'غير كابتن المواجهة المفتوحة يقدر يسجّل النتيجة.'

def display(c,ts):
    title='🏆 L3 Cup • '+c['game']
    if 'teams' not in c:
        return title,f"2 ضد 2 • <t:{c['start']}:F>\nسجّل بوحدك. كل جوج متتابعين فريق، الأول كابتن. من 4 حتى 8 لاعبين، الأخير كيبقى احتياط إلا كان العدد فردي.\n\n**{len(c['p'])}/8**  "+' '.join(f'<@{p}>' for p in c['p']),[('enter','تسجّل'),('cancel','إلغاء')]
    if not c['matches']: return title,'ما تجمعوش 4 لاعبين. التسجيل للدورة الجاية غادي يتحل بوحدو.',[]
    points=scores(c)
    lines=[]
    active=set()
    for j in sorted(range(len(points)),key=lambda j:-points[j]):
        a,b=c['teams'][j]
        lines.append(f'**{j+1}** • <@{a}> + <@{b}> • {points[j]} نقط')
    for m in c['matches']:
        a,b=m['pair']
        if 'winner' in m: status='فاز '+str(m['winner']+1)
        elif ts>=m['at']+SLOT: status='بلا تأكيد'
        elif ts>=m['at']:
            active.update(m['pair'])
            status=f"حتى <t:{m['at']+SLOT}:t> • {len(m['reports'])}/2"
        else: status=f"<t:{m['at']}:t>"
        lines.append(f'{a+1} vs {b+1} • {status}')
    if c.get('done'): title='🏁 الترتيب النهائي • '+c['game']
    else: lines.append('الكابتن هو الأول فكل فريق. لعبو فغرفة خاصة واتافقو على الرابح بالأزرار. كل فوز مؤكّد بـ3 نقط، التعادل فالترتيب كيبقى مشترك.')
    return title,'\n'.join(lines),[('win'+str(x),'ربح الفريق '+str(x+1)) for x in sorted(active)]

FAQ=[
('بطول tournoi cup tournament ff free fire','بطولة السبت 20:00 بتوقيت باريس. تسجّل من Events، 4 حتى 8 لاعبين، 2 ضد 2. الكابتن الأول فكل فريق كيأكد الرابح.'),
('كلان clan team','من لوحة V8 اختار كلاني باش تنشئ كلان أو تشوف الكود. الدخول بالكود، حتى 12 عضو.'),
('سكواد squad match لعب role رول','من squad اختار لعبتك باش تبان ساعة. زر لقالي شريك كيقلب على لاعب من نفس اللائحة، ورولات الألعاب اختيارية.'),
('coins coin نقط فلوس wallet shop','شوف /wallet و /shop. تحديات News فيها 45 Coins فالنهار، والستريك 30 كل 7 أيام.'),
('كليب clip suggestion اقتراح','طلّع فيديو فـ clips قبل نهاية الأحد. الاقتراحات فـ suggestions والتصويت 72 ساعة.'),
('عيد birthday profil بروفايل','عيد الميلاد اختياري فلوحة السكواد، الإلغاء بخانة خاوية. البطاقة من لوحة V8 والإنجازات فـ /profile.'),
('voice صوت فوكال','دخل لـ Create your room باش تفتح روم مؤقتة. الروم الخاوية كتتمسح بوحدها.')]

class Form(discord.ui.Modal):
    def __init__(self,cog,key):
        super().__init__(title='دخل للكلان' if key=='join' else 'سول على L3CHRAN',timeout=180)
        self.cog,self.key=cog,key
        self.field=discord.ui.TextInput(label='كود الدعوة' if key=='join' else 'سؤال بلا معلومات شخصية • OpenAI',max_length=16 if key=='join' else 240)
        self.add_item(self.field)

    async def on_submit(self,i):
        if i.guild_id!=ID or self.cog.get('frozen',{}) or not admitted(self.cog.bot,i.user):
            return await i.response.send_message('الخدمة موقوفة.',ephemeral=True)
        if self.key=='join':
            text=self.cog.clan(i.user.id,'join',self.field.value.strip().upper())
            return await i.response.send_message(text,ephemeral=True,allowed_mentions=NONE)
        await i.response.defer(ephemeral=True)
        await self.cog.answer(i,self.field.value)

class Arena(commands.Cog):
    def __init__(self,bot):
        self.bot=bot
        self.store=bot.store
        self.get,self.put=bot.l3.get,bot.l3.put
        self.role_lock=asyncio.Lock()
        self.images=asyncio.Semaphore(2)
        self.setup9()
        self.loop.start()

    @staticmethod
    def scope(c,ts):
        return min(3,max(-1,int((ts-c['start'])//SLOT)))+1

    def setup9(self):
        for sql in (
            "l9_matches(kind TEXT,stamp INTEGER,matchno INTEGER,player INTEGER,partner INTEGER,enemy1 INTEGER,enemy2 INTEGER,won INTEGER,game TEXT,PRIMARY KEY(kind,stamp,matchno,player))",
            "l9_items(person INTEGER,item TEXT,active INTEGER,PRIMARY KEY(person,item))",
            "l9_pairs(a INTEGER,b INTEGER,sender INTEGER,accepted INTEGER,at REAL,last_invite REAL DEFAULT 0,PRIMARY KEY(a,b))"):
            self.store.run("CREATE TABLE IF NOT EXISTS "+sql)
        self.store.run("CREATE INDEX IF NOT EXISTS l9_by_player ON l9_matches(player,stamp)")
        self.store.run("CREATE INDEX IF NOT EXISTS l9_by_date ON l9_matches(stamp)")
        if not self.get('launched9'):
            self.put('launched9',time.time())

    def archive(self,c,kind):
        if not c.get('matches'): return
        with self.store.db as db:
            for n,m in enumerate(c['matches']):
                if 'winner' not in m: continue
                a,b=m['pair']
                for x,y in ((a,b),(b,a)):
                    for j,p in enumerate(c['teams'][x]):
                        db.execute("INSERT OR IGNORE INTO l9_matches VALUES(?,?,?,?,?,?,?,?,?)",
                            (kind,c['start'],n,p,c['teams'][x][1-j],*c['teams'][y],int(x==m['winner']),c['game']))

    def record(self,uid):
        r=self.store.one("SELECT COUNT(*) n,COALESCE(SUM(won),0) w FROM l9_matches WHERE player=?",(uid,))
        return r['n'],r['w'],rank9(r['w'])

    def history(self,uid):
        n,w,rank=self.record(uid)
        lines=[f"🏅 **{rank}** • {w} ربحات من {n} ماتشات","Bronze 0 · Silver 3 · Gold 6 · Diamond 12 · Legend 20","آخر 10 ماتشات مؤكدة"]
        for r in self.store.all("SELECT * FROM l9_matches WHERE player=? ORDER BY stamp DESC,matchno DESC LIMIT 10",(uid,)):
            result="✅" if r['won'] else "❌"
            lines.append(f"{result} <t:{r['stamp']}:d> • {r['game']} {r['kind']} • مع <@{r['partner']}> ضد <@{r['enemy1']}> و <@{r['enemy2']}>")
        return "\n".join(lines)

    def enroll(self,c,person,action):
        if time.time()>=c["start"]: return "تسدّ التسجيل."
        for group in c['groups'].values():
            if person in group:
                if action=='cancel':
                    group.remove(person)
                    return "تلغى التسجيل."
                return "راك مسجّل."
        if action=='cancel': return "ما مسجّلش."
        clan=next((v['name'] for v in self.get('clans8',{}).values() if person in v['members']),None)
        if not clan: return "دخل لكلان من Gaming Hub أولا."
        group=c['groups'].get(clan,[])
        if len(group)>=2: return "الكلان ديالك عندو جوج لاعبين."
        if not group and sum(bool(v) for v in c['groups'].values())>=4:
            return "كملو 4 كلانات."
        c['groups'][clan]=group+[person]
        return "تسجّلتي مع "+clan+" • خاص جوج لاعبين من نفس الكلان."

    async def wars(self,g,now):
        events=g.get_channel(EVENTS_ID)
        if not events or not public_access(self.bot,g,events): raise ValueError('Events unavailable')
        ts=now.timestamp()
        c=self.get('war9')
        if not c or (c.get('posted') and ts>=c['start']+SLOT*3):
            date=now.date()+timedelta(days=(4-now.weekday())%7)
            start=datetime(date.year,date.month,date.day,20,tzinfo=PARIS)
            if now>=start+timedelta(seconds=SLOT*3): start+=timedelta(days=7)
            seq=self.get('war_seq',0)
            c=dict(start=int(start.timestamp()),game=ROTATION[seq%3],groups={},p=[])
            self.put('war_seq',seq+1)
        if 'teams' not in c:
            valid={v['name']:v['members'] for v in self.get('clans8',{}).values()}
            c['groups']={k:[u for u in group if u in valid.get(k,[]) and g.get_member(u)] for k,group in c['groups'].items()}
            c['groups']={k:v for k,v in c['groups'].items() if v}
            if ts>=c['start']:
                c['names']=[k for k,v in c['groups'].items() if len(v)==2]
                c['p']=[uid for k in c['names'] for uid in c['groups'][k]]
                schedule(c)
        if 'teams' in c and all(ts>=m['at']+SLOT or 'winner' in m for m in c['matches']): c['done']=True
        self.put('war9',c)
        self.archive(c,"Clan")
        title,body,items=display(c,ts)
        title=title.replace("L3 Cup","Clan Wars")
        if "teams" not in c:
            body=f"⚔️ <t:{c['start']}:F> • من 2 حتى 4 كلانات. كل لاعب يسجّل راسو، جوج من كل كلان. الأول كابتن. كل جولة 45 دقيقة.\n"
            body+="\n".join(k+" • "+" ".join(f"<@{u}>" for u in v) for k,v in c['groups'].items())
        else:
            body+="\n"+" · ".join(f"{n+1} {k}" for n,k in enumerate(c['names']))
        await self.post(events,'war_msg9',title,body,[(f"war{c['start']}_{self.scope(c,ts)}_{k}",v) for k,v in items],now)
        if c.get("done") and not c.get("posted"):
            await self.breaking(g,c,'Clan Wars')
            self.put('war9',{**c,'posted':True})

    async def breaking(self,g,c,label):
        if not any(scores(c)): return
        news=g.get_channel(L3_NEWS)
        if not news or not public_access(self.bot,g,news): return
        pts=scores(c)
        winners=[j for j,n in enumerate(pts) if n==max(pts)]
        names=[' + '.join(f'<@{p}>' for p in c['teams'][j]) for j in winners]
        card=discord.Embed(title=f"🔴 عاجل • {label} | {c['game']}",colour=0xEB4264,
            description="🏆 الصدارة بـ **"+str(max(pts))+" نقط**\n"+"\n".join(names))
        card.set_footer(text="L3CHRAN NEWS • النتائج المؤكدة فقط")
        await news.send(embed=card,allowed_mentions=NONE)

    async def month_star(self,g,now):
        end=now.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
        if self.get("star9")==end.timestamp() or now.hour<10: return
        start=(end-timedelta(days=1)).replace(day=1)
        news=g.get_channel(L3_NEWS)
        if not news or not public_access(self.bot,g,news): return
        rows=self.store.all("""SELECT player,SUM(won) w,COUNT(*) n FROM l9_matches WHERE stamp>=? AND stamp<?
            GROUP BY player HAVING SUM(won)>0 ORDER BY w DESC,n,player""",(start.timestamp(),end.timestamp()))
        leaders=[r for r in rows if g.get_member(r['player'])]
        if leaders:
            best=leaders[0]
            names=" · ".join(f"<@{r['player']}>" for r in leaders if (r['w'],r['n'])==(best['w'],best['n']))
            await news.send(f"👑 **Player of the Month • {start:%Y-%m}**\n{names[:1500]} • {best['w']} ربحات من {best['n']} ماتشات مؤكدة",allowed_mentions=NONE)
        self.put("star9",end.timestamp())

    def styles(self,uid):
        return {ITEMS[r['item']][0]:r['item'] for r in self.store.all("SELECT item FROM l9_items WHERE person=? AND active=1",(uid,)) if r['item'] in ITEMS}

    def buy(self,uid,item):
        genre,price,_=ITEMS[item]
        self.store.cosmetic_account(ID,uid)
        with self.store.db as db:
            owned=db.execute("SELECT active FROM l9_items WHERE person=? AND item=?",(uid,item)).fetchone()
            if not owned:
                if not db.execute("UPDATE cosmetic_wallet SET credits=credits-? WHERE guild=? AND user=? AND credits>=?",(price,ID,uid,price)).rowcount:
                    return "الرصيد ناقص. شوف /wallet"
            for name,(group,_,_) in ITEMS.items():
                if group==genre:
                    db.execute("UPDATE l9_items SET active=0 WHERE person=? AND item=?",(uid,name))
            enabled=not (owned and owned[0])
            db.execute("INSERT OR REPLACE INTO l9_items VALUES(?,?,?)",(uid,item,int(enabled)))
        return (f"تشرا بـ {price} Coins و" if not owned else "")+("تفعّل " if enabled else "تحيّد ")+item

    async def friend_action(self,i,key,reply):
        uid=i.user.id
        if key=='friends':
            rows=self.store.all("SELECT * FROM l9_pairs WHERE a=? OR b=?",(uid,uid))
            friends=[]; pending=[]
            for r in rows:
                other=r['a'] if uid==r['b'] else r['b']
                if r['accepted']: friends.append(f'<@{other}>')
                elif r['sender']!=uid: pending.append(f'<@{other}>')
            v=discord.ui.View(timeout=150)
            for n,(action,title) in enumerate([('add','صيفط طلب أو قبل طلب موجود'),('invite','دعي صديق يلعب معاك'),('remove','رفض طلب أو حذف الصداقة')]):
                v.add_item(discord.ui.UserSelect(placeholder=title,custom_id='v8_friend_'+action,row=n))
            return await i.response.send_message("🤝 صحابي • "+(" ".join(friends[:25]) or "—")+"\nطلبات • "+(" ".join(pending[:25]) or "—")+"\nباش تقبل طلب اختار نفس العضو فالخانة الأولى. الدعوات كتمشي فالخاص.",ephemeral=True,view=v,allowed_mentions=NONE)
        other=int(i.data['values'][0])
        member=i.guild.get_member(other)
        if not member or member.bot or other==uid: return await reply("اختار عضو آخر.")
        pair=tuple(sorted([uid,other]))
        row=self.store.one("SELECT * FROM l9_pairs WHERE a=? AND b=?",pair)
        now=time.time()
        if key=='friend_remove':
            self.store.run("DELETE FROM l9_pairs WHERE a=? AND b=?",pair)
            return await reply("تمسح الطلب أو الصداقة.")
        if key=='friend_add':
            if row:
                if row['accepted'] or row['sender']==uid: return await reply("مسجّل من قبل.")
                self.store.run("UPDATE l9_pairs SET accepted=1 WHERE a=? AND b=?",pair)
                return await reply("تقبلات الصداقة ✅")
            if self.store.one("SELECT COUNT(*) n FROM l9_pairs WHERE sender=? AND at>?",(uid,now-86400))['n']>=5:
                return await reply("الحد 5 طلبات فالنهار.")
            self.store.run("INSERT INTO l9_pairs(a,b,sender,accepted,at) VALUES(?,?,?,0,?)",(*pair,uid,now))
            return await reply("الطلب كيبان للعضو فـ صحابي لمدة 7 أيام.")
        if not row or not row['accepted']: return await reply("خاص تقبلو الصداقة بجوج.")
        game=self.store.one("SELECT game FROM l7_team WHERE person=? AND until>?",(uid,now))
        if not game: return await reply("اختار لعبتك من لوحة السكواد أولا.")
        if now-row['last_invite']<1800: return await reply("دعوة وحدة كل نص ساعة بين نفس الصديقين.")
        self.store.run("UPDATE l9_pairs SET last_invite=? WHERE a=? AND b=?",(now,*pair))
        try:
            await member.send(f"🎮 L3CHRAN • {i.user.mention} كيدعيك لـ {GAMES[game['game']]} فـ {i.channel.mention}. تقدر تحيد الصداقة من Gaming Hub.",allowed_mentions=NONE)
        except discord.HTTPException:
            return await reply("تعذّر إرسال الدعوة فالخاص.")
        await reply("تصيفطات الدعوة ✅")

    async def diagnostics(self,g,now):
        if now.minute%10: return
        self.store.run("DELETE FROM l9_pairs WHERE accepted=0 AND at<?",(time.time()-604800,))
        for key in ('team_panel','hub_msg8','cup_msg8','war_msg9'):
            mid=self.get(key)
            room=g.get_channel(EVENTS_ID if key in ('cup_msg8','war_msg9') else self.get('team',0))
            if not mid or not room or not public_access(self.bot,g,room): continue
            try: msg=await room.fetch_message(mid)
            except discord.NotFound:
                self.put(key,0)
                continue
            if msg.author.id==self.bot.user.id and not msg.components and key in ('team_panel','hub_msg8'):
                if key=='hub_msg8':
                    self.put(key+'_state',None)
                else:
                    from l3_community import squad_view
                    v=squad_view()
                    await msg.edit(view=v)
                    v.stop()
        if not self.bot.l3.tick.is_running():
            self.bot.l3.tick.start()
        self.put('diagnosed9',time.time())

    async def announce9(self,g,now):
        if self.get('published9') or not self.get('war_msg9') or not self.get('hub_msg8'): return
        room=g.get_channel(1575858535391297566)
        if not room or not public_access(self.bot,g,room): return
        link=f"https://discord.com/channels/{ID}"
        card=discord.Embed(title="⚔️ L3CHRAN V9 • واش الكلان ديالك واجد؟",colour=0xEB4264,
            description=f"[Clan Wars]({link}/{EVENTS_ID}/{self.get('war_msg9')}) كل جمعة 20:00 بتوقيت باريس. كل واحد يسجّل راسو، جوج من كل كلان. بطولة السبت باقية.\n\n[Gaming Hub]({link}/{self.get('team')}/{self.get('hub_msg8')}) • شوف سجل الماتشات والرانك، زيد صحابك ودعيهم يلعبو، وزيّن بطاقتك بالخلفيات والألقاب بالـCoins.")
        card.add_field(name="🏆 الطريق لـ Legend",value="Silver مع 3 ربحات، Gold مع 6، Diamond مع 12 وLegend مع 20. كنحسبو غير النتائج المؤكدة من دابا. لاعب الشهر بأكثر الربحات، فالتعادل الأقل ماتشات ومن بعد الصدارة مشتركة.",inline=False)
        card.add_field(name="📰 فـ News",value="نتائج البطولات، مجلة السيمانة وجوائز خفيفة على النشاط. كل نهار تحدّي إضافي كيربّحك 10 Coins.",inline=False)
        msg=await room.send(embed=card,allowed_mentions=NONE)
        self.put("published9",msg.jump_url)
        log.info("L3 V9 announcement %s",msg.jump_url)

    def cog_unload(self):
        self.loop.cancel()

    async def card(self,m,profile=False):
        stats=None
        if profile:
            def val(sql,*args):
                return (self.store.one(sql,args) or {}).get('n',0)
            xp=val('SELECT points n FROM xp WHERE guild=? AND user=?',ID,m.id)
            rank=1+val('SELECT COUNT(*) n FROM xp WHERE guild=? AND points>?',ID,xp)
            mins=val('SELECT voice_seconds n FROM activity WHERE guild=? AND user=?',ID,m.id)//60
            stats=(level(xp),rank,mins,val('SELECT rep n FROM l7_social WHERE person=?',m.id))
        async with self.images:
            try: data=await asyncio.wait_for(m.display_avatar.with_size(256).with_format('png').read(),5)
            except (discord.HTTPException,asyncio.TimeoutError): data=None
            return await asyncio.to_thread(picture,data,m.name,stats,self.styles(m.id) if profile else {},self.record(m.id)[2] if profile else None)

    async def answer(self,i,q):
        facts=[v for _,v in FAQ]
        answer='\n'.join([v for keys,v in FAQ if any(k in q.casefold() for k in keys.split())][:3] or facts)
        agent=self.bot.get_cog('AIAgent')
        if agent and agent.chat_authorized(i) and time.time()>=self.get('ai_retry',0) and agent.reserve_chat(i,time.monotonic()):
            try:
                result=await asyncio.wait_for(agent.answer('Answer only about L3CHRAN using these public facts. If unknown, say so. No links or mentions.\n'+'\n'.join(facts)+'\nQuestion: '+q),12)
                if result and not re.search(r'@|https?://|discord\.gg|<',result,re.I): answer=result[:1600]
            except Exception:
                self.put('ai_retry',time.time()+900)
        await i.followup.send(answer,ephemeral=True,allowed_mentions=NONE)

    def clan(self,uid,action,code=''):
        clans=self.get('clans8',{})
        mine=next((k for k,v in clans.items() if uid in v['members']),None)
        if action=='leave':
            if not mine: return 'ما عندكش كلان.'
            members=clans[mine]['members']
            members.remove(uid)
            if not members: del clans[mine]
            self.put('clans8',clans)
            return 'خرجتي من الكلان.'
        if mine and action!='clan': return 'خرج من الكلان ديالك قبل ما تدخل لواحد آخر.'
        if action=='join':
            if code not in clans or len(clans[code]['members'])>=12: return 'الكود ما صالحش أو الكلان عامر.'
            mine=code
            clans[mine]['members'].append(uid)
        elif not mine:
            mine=secrets.token_hex(5).upper()
            number=self.get('clan_seq',0)+1
            self.put('clan_seq',number)
            clans[mine]={'name':'L3 Squad '+str(number),'members':[uid]}
        self.put('clans8',clans)
        group=clans[mine]
        members=' '.join(f'<@{m}>' for m in group['members'])
        return f"🛡️ **{group['name']}** • {len(group['members'])}/12\n{members}\nكود الدعوة الخاص بالكلان • `{mine}`"

    async def role(self,i,index):
        async with self.role_lock:
            guild=i.guild
            name='🎮 '+GAMES[index]+' • L3'
            key='game_role8_'+str(index)
            role=guild.get_role(self.get(key,0))
            if self.bot.security.paused(ID) or self.get('frozen',{}): return 'تغيير الرولات موقوف مؤقتاً.'
            if not role:
                if any(r.name==name for r in guild.roles): return 'كاين رول بنفس الاسم، ما بدّلنا حتى صلاحية.'
                role=await guild.create_role(name=name,permissions=discord.Permissions.none(),mentionable=False,reason='L3CHRAN opt-in game badge')
                self.put(key,role.id)
            if (role.name!=name or role.permissions.value or role.managed or role>=guild.me.top_role
                    or any(role in c.overwrites for c in guild.channels)):
                return 'ما نقدروش نبدلو هاد الرول بأمان.'
            remove=role in i.user.roles
            await (i.user.remove_roles if remove else i.user.add_roles)(role,reason='L3CHRAN self-service game')
            return ('تحيّد ' if remove else 'تزاد ')+name

    def partner(self,guild,uid):
        rows=self.store.all('SELECT person,game,until FROM l7_team WHERE until>? ORDER BY until',(time.time(),))
        valid={str(r['person']):r['until'] for r in rows}
        me=next((r for r in rows if r['person']==uid),None)
        if not me: return 'اختار لعبتك من لوحة السكواد اللولة.'
        queue={k:v for k,v in self.get('pair8',{}).items() if valid.get(k)==v}
        for r in rows:
            other=r['person']
            if other==uid or r['game']!=me['game'] or not guild.get_member(other) or str(other) not in queue: continue
            queue.pop(str(other),None)
            queue.pop(str(uid),None)
            self.put('pair8',queue)
            self.store.run('DELETE FROM l7_team WHERE person IN (?,?)',(uid,other))
            return (other,GAMES[me['game']])
        queue[str(uid)]=me['until']
        self.put('pair8',queue)
        return 'كتسنّى شريك فـ '+GAMES[me['game']]+'، ملي نلقاوه غادي توصلك رسالة فالخاص. خرج من اللائحة باش تلغي.'

    @commands.Cog.listener()
    async def on_member_remove(self,member):
        if member.guild.id==ID:
            self.clan(member.id,'leave')
            self.store.run('DELETE FROM l9_pairs WHERE a=? OR b=?',(member.id,member.id))

    @commands.Cog.listener()
    async def on_interaction(self,i):
        if i.guild_id!=ID or i.type!=discord.InteractionType.component or i.user.bot: return
        custom=(i.data or {}).get('custom_id','')
        if not custom.startswith('v8_'): return
        key=custom[3:]
        async def reply(text):
            await i.response.send_message(text,ephemeral=True,allowed_mentions=NONE)
        if self.get('frozen',{}) or not admitted(self.bot,i.user) or not public_access(self.bot,i.guild,i.channel):
            return await reply('الخدمة موقوفة أو خاصك تكمل التحقق.')
        match=re.fullmatch(r'(war|cup)([0-9]+)_([0-4])_(enter|cancel|win[0-3])',key)
        if i.channel_id==EVENTS_ID and match:
            war=match[1]=='war'
            state='war9' if war else 'cup8'
            c=self.get(state)
            if not c or i.message.id!=self.get('war_msg9' if war else 'cup_msg8') or c['start']!=int(match[2]):
                return await reply('هاد الدورة تسالات.')
            if self.scope(c,time.time())!=int(match[3]): return await reply('تبدلات الجولة. تسنّى تحديث اللوحة.')
            action=match[4]
            if war and action in ('enter','cancel'):
                result=self.enroll(c,i.user.id,action)
            else:
                result=play(c,i.user.id,action,time.time())
            self.put(state,c)
            self.archive(c,'Clan' if war else 'Cup')
            return await reply(result)
        if i.channel_id==EVENTS_ID: return await reply("عاود افتح اللوحة المحدّثة.")
        if i.channel_id==self.get('team') and key in ('friend_add','friend_invite','friend_remove'):
            return await self.friend_action(i,key,reply)
        if i.channel_id==self.get('team') and key.startswith('buy_') and key[4:] in ITEMS:
            return await reply(self.buy(i.user.id,key[4:]))
        if i.channel_id!=self.get('team') or i.message.id!=self.get('hub_msg8'):
            return await reply('استعمل لوحة السكواد الحالية.')
        if key=='friends': return await self.friend_action(i,key,reply)
        if key=='history': return await reply(self.history(i.user.id))
        if key=='style':
            owned={r['item'] for r in self.store.all('SELECT item FROM l9_items WHERE person=?',(i.user.id,))}
            buttons=[('buy_'+k,k+(' ✓' if k in owned else ' • '+str(v[1]))) for k,v in ITEMS.items()]
            return await i.response.send_message("الخلفيات 80 والألقاب 50 Coins. ضغطة كتشري وكتفعّل، والمملوك ✓ كتبدلو أو تحيدو بلا مصاريف. شوف النتيجة فـ بطاقتي.",view=view(buttons),ephemeral=True)
        if key in ('join','help'): return await i.response.send_modal(Form(self,key))
        if key in ('clan','leave'): return await reply(self.clan(i.user.id,key))
        if key=='match':
            result=self.partner(i.guild,i.user.id)
            if isinstance(result,str): return await reply(result)
            other,game=result
            member=i.guild.get_member(other)
            await reply(f'🎮 شريكك فـ {game} هو <@{other}>. تلاقاو فـ squad.')
            try: await member.send(f'🎮 لقينا ليك شريك فـ {game} • {i.user.mention} فـ {i.channel.mention}',allowed_mentions=NONE)
            except discord.HTTPException:
                await i.channel.send(f'🎮 {game} • {i.user.mention} + <@{other}>',allowed_mentions=NONE)
            return
        await i.response.defer(ephemeral=True)
        try:
            if key=='profile':
                image=await self.card(i.user,True)
                return await i.followup.send(file=discord.File(image,filename='L3CHRAN.png'),ephemeral=True)
            if re.fullmatch('role[0-5]',key):
                return await i.followup.send(await self.role(i,int(key[-1])),ephemeral=True)
        except Exception:
            log.exception('L3 V8 interaction failed')
            await i.followup.send('ما قدرناش نكمّلو دابا. عاود جرّب من بعد.',ephemeral=True)

    async def post(self,room,key,title,body,items,now):
        mid=self.get(key)
        state=[title,body,[k for k,_ in items]]
        card=discord.Embed(title=title,description=body,colour=0xEB4264)
        card.set_footer(text='L3CHRAN • التحديث كل دقيقة')
        if mid:
            try:
                if self.get(key+'_state')==state:
                    if now.minute%10==0: await room.fetch_message(mid)
                    return
                v=view(items)
                await room.get_partial_message(mid).edit(embed=card,view=v,allowed_mentions=NONE)
                if v: v.stop()
                self.put(key+'_state',state)
                return
            except discord.NotFound: pass
        v=view(items)
        msg=await room.send(embed=card,view=v,allowed_mentions=NONE)
        if v: v.stop()
        self.put(key,msg.id)
        self.put(key+'_state',state)
        log.info('L3 V9 %s %s',key,msg.jump_url)

    async def boards(self,g,now):
        squad=g.get_channel(self.get('team',0))
        events=g.get_channel(EVENTS_ID)
        if not all(c and public_access(self.bot,g,c) for c in (squad,events)):
            raise ValueError('Missing public gaming boards')
        body=('اختار لعبتك من لوحة السكواد، ومن بعد ضغط على **لقالي شريك** باش تلقى لاعب باغي نفس اللعبة. ملي تتجمعو غادي نحيدكم من اللائحة.\n\n'
              '**كلاني** كيصايب ليك كلان وكود خاص، أو كيوريك الأعضاء ديالك.\nرولات الألعاب اختيارية، ضغط مرة أخرى باش تحيد الرول.\nزر المساعد كيرد فالخاص، السؤال يقدر يتصيفط لـ OpenAI.')
        items=[('match','لقالي شريك'),('profile','بطاقتي'),('help','سول المساعد'),('clan','كلاني'),('join','دخل بكود'),('leave','خرج من الكلان')]
        items.extend(('role'+str(j),name) for j,name in enumerate(GAMES))
        items.extend([('history','🏆 الرانك والسجل'),('friends','🤝 صحابي'),('style','🎨 ستايل البطاقة')])
        await self.post(squad,'hub_msg8','⚡ L3CHRAN • Gaming Hub V9',body,items,now)
        ts=now.timestamp()
        c=self.get('cup8')
        if not c or (c.get('posted') and ts>=c['start']+3*SLOT):
            seq=self.get('cup_seq8',0)
            c=dict(start=next_start(now),game=ROTATION[seq%3],p=[])
            self.put('cup_seq8',seq+1)
        if 'teams' not in c:
            c['p']=[uid for uid in c['p'] if g.get_member(uid)]
            if ts>=c['start']: schedule(c)
        if 'teams' in c and all(ts>=m['at']+SLOT or 'winner' in m for m in c['matches']): c['done']=True
        self.put('cup8',c)
        title,body,items=display(c,ts)
        self.archive(c,'Cup')
        await self.post(events,'cup_msg8',title,body,[(f"cup{c['start']}_{self.scope(c,ts)}_{k}",v) for k,v in items],now)
        if c.get('done') and not c.get('posted'):
            await self.breaking(g,c,'L3 Cup')
            self.put('cup8',{**c,'posted':True})
        if not self.get('release8'):
            ann=g.get_channel(1575858535391297566)
            if ann and public_access(self.bot,g,ann):
                link=f'https://discord.com/channels/{ID}'
                card=discord.Embed(title='🎮 L3CHRAN V8 • شكون غادي يربح أول بطولة؟',colour=0xEF4262,
                    description=f"البداية بـ **Free Fire**، من بعدها CS2 وVALORANT بالتناوب. كل سبت مع 20:00 بتوقيت باريس.\n[تسجّل فالبطولة]({link}/{events.id}/{self.get('cup_msg8')}) • 2 ضد 2، ترتيب التسجيل كيجمع الفرق، 45 دقيقة للجولة والكابتنات بجوج كيأكدو الرابح.\n\n[دخل للـ Gaming Hub]({link}/{squad.id}/{self.get('hub_msg8')}) باش تصايب كلان، تلقى شريك، تختار رولات الألعاب أو تشوف بطاقتك وتسول المساعد.\n\n🏅 تهاني الإنجازات فالخاص، بطاقات ترحيب واحتفالات بعدد الأعضاء، وحصيلة النشاط فـ News.")
                sent=await ann.send(embed=card,allowed_mentions=NONE)
                self.put('release8',sent.jump_url)
                log.info('L3 V8 announcement %s',sent.jump_url)

    async def notices(self,g,now):
        size=g.member_count or 0
        high=self.get('size8')
        if high is None: self.put('size8',size)
        elif size>high:
            goals=[x for x in (50,100,200,300,400,500,750,1000,1500,2000,3000,5000,10000) if high<x<=size]
            if goals:
                news=g.get_channel(L3_NEWS)
                if news and public_access(self.bot,g,news):
                    await news.send(f'🎊 العشران وصلو لـ **{max(goals)} عضو**! مرحبا بالوجوه الجديدة وشكراً لكل واحد كيزيد فالنشاط 🎉',allowed_mentions=NONE)
            self.put('size8',size)
        first=not self.get('badges8_ready')
        notices=[]
        for m in g.members:
            if m.bot: continue
            current=self.bot.l3.achievements(m.id)
            if not current: continue
            key=f'notified8:{m.id}'
            old=self.get(key,[])
            new=[label for label in current if label not in old]
            if new:
                self.put(key,old+new)
                if not first:
                    notices.append((m,new))
                    if len(notices)>=5: break
        if first: self.put('badges8_ready',True)
        for m,new in notices:
            try: await m.send('🏅 **L3CHRAN** • مبروك عليك '+' · '.join(new)+'! شوف البروفايل ديالك بـ /profile',allowed_mentions=NONE)
            except discord.HTTPException: pass

    def insight(self):
        day=datetime.now(PARIS).date().isoformat()
        points={x['kind']:x['n'] for x in self.store.all('SELECT kind,SUM(total) n FROM l3_activity WHERE day=? GROUP BY kind',(day,))}
        n=self.store.one('SELECT COUNT(DISTINCT person) n FROM l3_activity WHERE day=?',(day,))['n']
        active=self.store.one('SELECT COUNT(*) n FROM l7_team WHERE until>?',(time.time(),))['n']
        players=len(self.get('cup8',{}).get('p',[]))
        if active>=2: idea='كاينين لاعبين فالسكواد، مناسب تجمعهم فسهرة.'
        elif not points.get('voice'): idea='جرّب سهرة قصيرة فـ Earth.'
        elif not points.get('chat'): idea='جرّب تحدّي أحسن لقطة فـ clips.'
        elif players<4: idea='ذكّر العشران بالتسجيل فالبطولة.'
        else: idea='العدد كافي للبطولة، جرّب تمارين قبل السبت.'
        return f'👥 {n} نشيطين • {active} كيقلبو على فريق • {players} فالبطولة\n💡 {idea}'

    @tasks.loop(minutes=1)
    async def loop(self):
        g=self.bot.get_guild(ID)
        if not g or g.unavailable or not self.bot.is_ready() or self.get('frozen',{}): return
        now=datetime.now(PARIS)
        for fn in (self.boards,self.wars,self.notices,self.month_star,self.diagnostics,self.announce9):
            key='fault8:'+fn.__name__
            try:
                await fn(g,now)
                if self.get(key): self.put(key,None)
            except Exception:
                log.exception('L3 V8 failed %s',fn.__name__)
                faults=self.get(key) or {'n':0,'last':0}
                faults['n']+=1
                if faults['n']>=3 and time.time()-faults['last']>21600:
                    faults['last']=time.time()
                    await self.bot.l3.owner_note(g,f'⚠️ L3CHRAN • تعثّرات الخدمة {fn.__name__} ثلاث مرات. غادي نعاود المحاولة أوتوماتيكياً.')
                self.put(key,faults)

    @loop.before_loop
    async def ready(self):
        await self.bot.wait_until_ready()
