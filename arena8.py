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

def picture(data,name,stats):
    im=Image.new('RGB',(960,340),'#181129')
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
    line(55,'L3CHRAN    /    '+('PLAYER CARD' if stats else 'WELCOME'),24,'#ff8095')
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
('coins coin نقط فلوس wallet shop','شوف /wallet و /shop. تحديات News فيها 35 Coins فالنهار، والستريك 30 كل 7 أيام.'),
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
        self.loop.start()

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
            return await asyncio.to_thread(picture,data,m.name,stats)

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
        if member.guild.id==ID: self.clan(member.id,'leave')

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
        if i.channel_id==EVENTS_ID and re.fullmatch('enter|cancel|win[0-3]',key):
            c=self.get('cup8')
            if not c or i.message.id!=self.get('cup_msg8'): return await reply('هاد الدورة تسالات.')
            result=play(c,i.user.id,key,time.time())
            self.put('cup8',c)
            return await reply(result)
        if i.channel_id!=self.get('team') or i.message.id!=self.get('hub_msg8'):
            return await reply('استعمل لوحة السكواد الحالية.')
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
        log.info('L3 V8 %s %s',key,msg.jump_url)

    async def boards(self,g,now):
        squad=g.get_channel(self.get('team',0))
        events=g.get_channel(EVENTS_ID)
        if not all(c and public_access(self.bot,g,c) for c in (squad,events)):
            raise ValueError('Missing public gaming boards')
        body=('اختار لعبتك من لوحة السكواد، ومن بعد ضغط على **لقالي شريك** باش تلقى لاعب باغي نفس اللعبة. ملي تتجمعو غادي نحيدكم من اللائحة.\n\n'
              '**كلاني** كيصايب ليك كلان وكود خاص، أو كيوريك الأعضاء ديالك.\nرولات الألعاب اختيارية، ضغط مرة أخرى باش تحيد الرول.\nزر المساعد كيرد فالخاص، السؤال يقدر يتصيفط لـ OpenAI.')
        items=[('match','لقالي شريك'),('profile','بطاقتي'),('help','سول المساعد'),('clan','كلاني'),('join','دخل بكود'),('leave','خرج من الكلان')]
        items.extend(('role'+str(j),name) for j,name in enumerate(GAMES))
        await self.post(squad,'hub_msg8','⚡ L3CHRAN • Gaming Hub',body,items,now)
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
        await self.post(events,'cup_msg8',title,body,items,now)
        if c.get('done') and not c.get('posted'):
            if any(scores(c)): await events.send(embed=discord.Embed(title=title,description=body,colour=0xFFBD53),allowed_mentions=NONE)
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
        for fn in (self.boards,self.notices):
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
