"""TOV4R multi-guild dashboard and preview-first web setup wizard.

Uses Discord OAuth2 identify+guilds, per-guild Manage Server checks, short
server-side sessions and same-origin CSRF protection. The existing owner's
DASHBOARD_KEY remains usable (as an Authorization header, never in URLs).

Requires DISCORD_OAUTH_CLIENT_SECRET and DASHBOARD_BASE_URL for OAuth.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

import aiohttp
import discord
from aiohttp import web

from server_templates import (
    TEMPLATES, styled_category_name, styled_channel_name, styled_role_name,
)
from focus_setup import candidates, restore_server
from setup_service import SETUP_ROLES, setup_role
from unified_setup import provision_all as provision_server
from level_rewards import TIERS, reward_role
from store import validate_config

LOG = logging.getLogger("tov4r.dashboard")
API = "https://discord.com/api/v10"
MANAGE_GUILD = 1 << 5
ADMINISTRATOR = 1 << 3
SESSION_SECONDS = 3600
STATE_SECONDS = 600
PLAN_SECONDS = 600
SAFE_CONFIG = frozenset({
    "levels", "antispam", "anti_invites", "voice_xp", "security_enabled",
    "welcome_text", "blocked_words", "xp_cooldown", "language", "anti_links", "automod_progressive",
    "voice_rooms_enabled", "voice_panel_enabled", "tickets_enabled", "ai_enabled", "goodbye_enabled",
})


class DashboardV2:
    def __init__(self, bot):
        self.bot = bot
        self.owner_key = os.getenv("DASHBOARD_KEY", "").strip()
        self.secret = os.getenv("DISCORD_OAUTH_CLIENT_SECRET", "").strip()
        self.base_url = os.getenv("DASHBOARD_BASE_URL", "").rstrip("/")
        self.enabled = bool(
            self.secret and self.base_url
            and (self.base_url.startswith("https://")
                 or self.base_url.startswith("http://localhost:")
                 or self.base_url.startswith("http://127.0.0.1:"))
        )
        self.sessions = {}  # sid -> authenticated OAuth token and CSRF
        self.pending = {}   # random OAuth state -> timestamp
        self.plans = {}     # random preview id -> actor, guild, fingerprint
        self._timeout = aiohttp.ClientTimeout(total=12)

    def register(self, app):
        app.router.add_get("/l3", self.l3_page)
        app.router.add_get("/l3/app.js", self.l3_js)
        app.router.add_get("/l3/style.css", self.l3_css)
        app.router.add_get("/api/v2/l3", self.l3_owner)
        app.router.add_put("/api/v2/l3", self.l3_owner)
        app.router.add_get("/wizard", self.page)
        app.router.add_get("/wizard/assets/{name}", self.asset)
        app.router.add_get("/auth/login", self.login)
        app.router.add_get("/auth/callback", self.callback)
        app.router.add_post("/auth/logout", self.logout)
        app.router.add_get("/api/v2/meta", self.meta)
        app.router.add_get("/api/v2/bootstrap", self.bootstrap)
        app.router.add_post("/api/v2/guild/{guild}/preview", self.preview)
        app.router.add_post("/api/v2/guild/{guild}/apply", self.apply)
        app.router.add_put("/api/v2/guild/{guild}/settings", self.settings)
        app.router.add_post("/api/v2/guild/{guild}/restore", self.restore)

    @staticmethod
    def _new_id():
        return secrets.token_urlsafe(32)

    def _prune(self):
        now = time.time()
        self.pending = {k:v for k,v in self.pending.items()
                        if v["at"] + STATE_SECONDS >= now}
        self.sessions = {k:v for k,v in self.sessions.items()
                         if v["expires"] >= now}
        self.plans = {k:v for k,v in self.plans.items()
                      if v["at"] + PLAN_SECONDS >= now}

    @property
    def _secure_cookies(self):
        return self.base_url.startswith("https://")

    async def l3_owner(self, request):
        from l3_community import L3_ID, PARIS
        from datetime import datetime
        principal = self._principal(request)
        bot = self.bot
        guild = bot.get_guild(L3_ID)
        if not bot.is_ready() or not guild or guild.unavailable:
            raise web.HTTPServiceUnavailable()
        if not principal["sid"] or principal["actor"] != str(guild.owner_id):
            raise web.HTTPForbidden()
        community = bot.l3
        if request.method == "PUT":
            self._csrf_check(request, principal)
            data = await self._json(request)
            if set(data) != {"key","enabled"} or data["key"] not in ("board_enabled","prompt_enabled") or type(data["enabled"]) is not bool:
                raise web.HTTPBadRequest()
            if principal["actor"] != str(guild.owner_id):
                raise web.HTTPForbidden()
            community.put(data["key"],data["enabled"])
        day = datetime.now(PARIS).date().isoformat()
        stats = bot.store.one("""SELECT COUNT(DISTINCT person) active,
            COALESCE(SUM(CASE WHEN kind='chat' THEN total ELSE 0 END),0) chat,
            COALESCE(SUM(CASE WHEN kind='voice' THEN total ELSE 0 END),0) voice
            FROM l3_activity WHERE day=?""",(day,))
        stats.update(bot.store.one("""SELECT COUNT(CASE WHEN paid>=35 THEN 1 END) completed,
            COALESCE(SUM(paid),0) coins FROM l3_missions WHERE day=?""",(day,)))
        stats["members"] = guild.member_count
        return web.json_response(dict(stats=stats,day=day,csrf=principal["csrf"],overview=community.overview9(guild,datetime.fromisoformat(day).date()),
            frozen=bool(community.get("frozen",{})),
            settings={k:community.get(k,True) for k in ("board_enabled","prompt_enabled")}))

    async def l3_page(self, request):
        return web.Response(content_type="text/html",text="""<!doctype html>
<html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>L3CHRAN • Owner</title><link rel="stylesheet" href="/l3/style.css">
<main><header dir="ltr"><strong>L3CHRAN</strong><small>OWNER / 09</small></header>
<h1>نشاط اليوم</h1><p id="status" role="status">كنراجع الصلاحيات…</p>
<a hidden href="/auth/login?to=l3" id="login">دخول المالك بـ Discord</a>
<section hidden id="panel"><div id="metrics"></div>
<h2>آخر 7 أيام</h2>
<div class="weekly">
<strong id="score"></strong><p id="split"></p>
<p id="checks"></p><p id="diag"></p>
<details><summary>كيفاش كيتحسب المؤشر؟</summary>
<p>5 نقط لكل نهار فيه نشاط، وحتى 15 حسب نسبة الأعضاء النشيطين من الأعضاء بلا بوتات. كل فحص ناجح من الخمسة كيزيد 10. المؤشر تقريبي وما كيضمنش الأمان.</p></details>
</div>
<h3>نقط الشات والفوكال</h3><div id="chart"></div>
<p>الأحمر للشات والبنفسجي للفوكال. العدد بين القوسين هو عدد الأعضاء النشيطين. النهار الحالي باقي ما سالاش.</p>
<h2>النشر التلقائي</h2>
<article><div><b>تحديات اليوم</b><p>فـ News مع 10 دالصباح. إلا وقفتي النشر، النقط كتبقى كتتحسب.</p></div><button id="board_enabled"></button></article>
<article><div><b>تنشيط الشات</b><p>سؤال واحد فالنهار بين 12 و21 من بعد 3 سوايع ديال السكوت.</p></div><button id="prompt_enabled"></button></article>
<footer>توقيت باريس · النقط كتحترم مهلة المشاركة</footer>
<button id="logout">خروج</button></section></main><script src="/l3/app.js"></script></html>""")

    async def l3_css(self, request):
        return web.Response(content_type="text/css",text="""
*{box-sizing:border-box}body{margin:0;color:#faf9ff;background:radial-gradient(ellipse at 80% 0,#301933,transparent 58%),#0c0b11;min-height:100vh;font:16px/1.6 system-ui}
main{width:min(92%,780px);margin:auto;padding:36px 0}header,article{display:flex;justify-content:space-between;align-items:center;gap:14px}
header{letter-spacing:3px;border-bottom:1px solid #ffffff24;padding-bottom:20px}small{color:#ff8295}h1{margin:32px 0 0}p,footer{margin:4px 0;color:#c3bdce;font-size:14px}
#metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:22px 0 32px}
article,#metrics div{background:#1b1924;border:1px solid #ffffff14;border-radius:16px;padding:18px}
#metrics div{color:#c3bdce;font-size:14px}strong{color:white}#metrics strong{display:block;font-size:30px}
#metrics div:first-child{background:#542461}article,footer{margin-bottom:12px}
a,button{background:#ff96aa;border:0;border-radius:24px;padding:10px 18px;font:inherit;color:#160f19;cursor:pointer;white-space:nowrap;text-decoration:none}
button[aria-pressed=true]{background:#97eed3}button:disabled{opacity:.55}#logout{background:#312c3e;color:white}a:not([hidden]){display:inline-block;margin-top:24px}
.weekly,#chart{background:#1b1924;border:1px solid #ffffff14;border-radius:16px;padding:18px}
#score{font-size:28px;color:#99efd6}
#chart div{display:grid;grid-template-columns:78px auto 42px;align-items:center;font-size:13px;gap:3px 8px;margin-bottom:12px;direction:ltr}
#chart b{grid-row:span 2;font-weight:500}progress{width:100%;height:13px;accent-color:#ff6587}progress:last-of-type{accent-color:#b793ff}
summary{cursor:pointer}h3{margin-bottom:10px}
@media(max-width:540px){#metrics{grid-template-columns:repeat(2,1fr)}article,#metrics div{padding:13px}}""")

    async def l3_js(self, request):
        return web.Response(content_type="application/javascript",text="""
const el=id=>document.getElementById(id);
let csrf='',busy=false;
const names={active:'أعضاء نشيطين',members:'أعضاء السيرفر',completed:'كمّلو التحديين',chat:'نقط الشات',voice:'نقط الفوكال',coins:'Coins من التحديات'};
async function refresh(change){
 if(busy)return;
 busy=true;
 document.querySelectorAll('button').forEach(b=>b.disabled=true);
 try{
 const r=await fetch('/api/v2/l3',change?{method:'PUT',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(change)}:{});
 if(!r.ok)throw Error(r.status);
 const d=await r.json();
 csrf=d.csrf;
 el('status').textContent=d.day+' · '+(d.frozen?'النشر موقوف بسبب Lockdown':'متصل')+(change?' · تحفّظ التغيير':'');
 el('login').hidden=true;
 el('panel').hidden=false;
 el('metrics').replaceChildren(...Object.entries(names).map(([k,label])=>{
 let div=document.createElement('div'),num=document.createElement('strong');
 num.textContent=d.stats[k]??'—';div.append(label,num);return div;
 }));
 const o=d.overview;
 el('score').textContent=o.total+' / 100';
 el('split').textContent='النشاط '+o.activity+'/50 · مؤشرات الحماية '+o.security+'/50 · '+o.active+' أعضاء نشيطين';
 el('checks').textContent=Object.entries(o.checks).map(([k,v])=>(v?'✅ ':'⚠️ ')+k).join(' · ');
 el('diag').textContent=o.diagnosed?'آخر فحص للوحات '+new Date(o.diagnosed*1000).toLocaleString('fr-FR',{timeZone:'Europe/Paris'})+' (Paris)':'الفحص الأول مبرمج';
 const max=Math.max(1,...o.series.flatMap(x=>[x.voice,x.chat]));
 el('chart').replaceChildren(...o.series.map(x=>{
  const row=document.createElement('div'),day=document.createElement('b');
  day.textContent=x.day.slice(5)+' ('+x.people+')';row.append(day);
  for(const k of ['chat','voice']){
   const p=document.createElement('progress'),num=document.createElement('span');
   p.max=max;p.value=x[k];p.setAttribute('aria-label',x.day+' '+k);num.textContent=x[k];row.append(p,num);
  }return row;
 }));
 for(const [key,enabled] of Object.entries(d.settings)){
 let b=el(key);b.textContent=enabled?'خدام':'موقوف';b.setAttribute('aria-pressed',String(enabled));
 b.onclick=()=>refresh({key,enabled:!enabled});
 }
 }catch(e){
 el('panel').hidden=true;
 el('login').hidden=!['401','403'].includes(e.message);
 el('status').textContent=e.message==='401'?'دخل بحساب مول السيرفر':e.message==='403'?'هاد الحساب ما عندوش الصلاحية.':'تعذّر الاتصال، عاود حمّل الصفحة.';
 }finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false)}
}
el('logout').onclick=async()=>{await fetch('/auth/logout',{method:'POST',headers:{'X-CSRF-Token':csrf,'Content-Type':'application/json'},body:'{}'});location.reload()};
refresh();setInterval(()=>{if(!document.hidden&&!el('panel').hidden)refresh()},60000);
""")

    async def page(self, request):
        return web.FileResponse(Path(__file__).parent / "web" / "wizard.html")

    async def asset(self, request):
        name = request.match_info["name"]
        if name not in ("wizard.js", "wizard.css"):
            raise web.HTTPNotFound()
        return web.FileResponse(Path(__file__).parent / "web" / name)

    async def meta(self, request):
        return web.json_response({
            "oauth_enabled": self.enabled,
            "bot_connected": self.bot.is_ready(),
            "oauth_login_url": "/auth/login" if self.enabled else None,
            "templates": [{"id": key, "name": spec["title"]}
                          for key, spec in TEMPLATES.items()],
        })

    async def login(self, request):
        if not self.enabled:
            raise web.HTTPServiceUnavailable(
                text="Discord login not configured. Contact the dashboard owner."
            )
        self._prune()
        nonce = self._new_id()
        self.pending[nonce] = {"at": time.time(), "l3": request.query.get("to")=="l3"}
        redirect = self.base_url + "/auth/callback"
        url = "https://discord.com/oauth2/authorize?" + urlencode({
            "client_id": str(self.bot.application_id),
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": "identify guilds",
            "state": nonce,
            "prompt": "consent",
        })
        reply = web.HTTPFound(url)
        reply.set_cookie(
            "tov4r_oauth_state", nonce,
            max_age=STATE_SECONDS, secure=self._secure_cookies,
            httponly=True, samesite="Lax", path="/",
        )
        raise reply

    async def _discord(self, method, url, *, access_token=None, data=None):
        headers = {"Accept": "application/json"}
        if access_token:
            headers["Authorization"] = "Bearer " + access_token
        auth = None
        if data is not None:
            auth = aiohttp.BasicAuth(str(self.bot.application_id), self.secret)
        async with aiohttp.ClientSession(timeout=self._timeout) as session:
            async with session.request(method, url, headers=headers,
                                       auth=auth, data=data) as response:
                if response.status >= 400:
                    LOG.warning("Discord OAuth call rejected status=%s endpoint=%s",
                                response.status, url.split("?")[0])
                    raise web.HTTPUnauthorized(text="Discord authorization expired or denied")
                return await response.json()

    async def callback(self, request):
        if not self.enabled:
            raise web.HTTPNotFound()
        self._prune()
        state = request.query.get("state", "")
        cookie_state = request.cookies.get("tov4r_oauth_state", "")
        info = self.pending.pop(state, None)
        if not state or not cookie_state or not hmac.compare_digest(state, cookie_state):
            raise web.HTTPForbidden(text="Invalid login state")
        if not info or info["at"] + STATE_SECONDS < time.time():
            raise web.HTTPForbidden(text="Expired login session")
        code = request.query.get("code", "")
        if not code or request.query.get("error"):
            raise web.HTTPBadRequest(text="Discord login declined")
        token = await self._discord("POST", API + "/oauth2/token", data={
            "grant_type": "authorization_code",
            "code": code, "redirect_uri": self.base_url + "/auth/callback",
        })
        if not token.get("access_token") or not {"identify", "guilds"}.issubset(
            set(token.get("scope", "").split())
        ):
            raise web.HTTPForbidden(text="OAuth permissions missing")
        user = await self._discord(
            "GET", API + "/users/@me", access_token=token["access_token"]
        )
        sid = self._new_id()
        self.sessions[sid] = {
            "user": {"id": str(user["id"]), "username": user.get("username", "Discord")},
            "access_token": token["access_token"], "csrf": self._new_id(),
            "expires": min(time.time() + SESSION_SECONDS,
                           time.time() + int(token.get("expires_in", SESSION_SECONDS))),
        }
        response = web.HTTPFound("/l3" if info.get("l3") else "/wizard")
        response.set_cookie(
            "tov4r_session", sid, max_age=SESSION_SECONDS,
            httponly=True, secure=self._secure_cookies,
            samesite="Lax", path="/",
        )
        response.del_cookie("tov4r_oauth_state", path="/")
        raise response

    def _principal(self, request):
        supplied = request.headers.get("Authorization", "")
        if self.owner_key and hmac.compare_digest(
            supplied, "Bearer " + self.owner_key
        ):
            return {"actor": "owner", "user": "Dashboard owner",
                    "sid": None, "token": None, "csrf": None}
        sid = request.cookies.get("tov4r_session", "")
        user = self.sessions.get(sid)
        if not user or user["expires"] < time.time():
            raise web.HTTPUnauthorized(text="Discord login required")
        return {"actor": str(user["user"]["id"]), "user": user["user"]["username"],
                "sid": sid, "token": user["access_token"], "csrf": user["csrf"]}

    async def _admin_guilds(self, principal):
        if principal["sid"] is None:
            return {str(g.id): g for g in self.bot.guilds}
        guilds = await self._discord(
            "GET", API + "/users/@me/guilds",
            access_token=principal["token"]
        )
        permitted = {}
        principal['setup_guilds'] = set()
        for item in guilds:
            try:
                allowed = bool(item.get("owner")) or (
                    int(item.get("permissions", "0")) & (MANAGE_GUILD | ADMINISTRATOR)
                ) != 0
                if allowed:
                    guild = self.bot.get_guild(int(item["id"]))
                    if guild is not None:
                        permitted[str(guild.id)] = guild
                        if str(guild.owner_id)==principal['actor'] or int(item.get('permissions','0')) & ADMINISTRATOR:
                            principal['setup_guilds'].add(str(guild.id))
            except (ValueError, TypeError, KeyError):
                continue
        return permitted

    @staticmethod
    def _can_setup(principal, guild):
        return principal['sid'] is None or str(guild.id) in principal.get('setup_guilds', set())

    def _csrf_check(self, request, principal):
        if principal["sid"] is None:
            return  # Bearer header owner access cannot be forged by form posts.
        supplied = request.headers.get("X-CSRF-Token", "")
        if not supplied or not hmac.compare_digest(supplied, principal["csrf"]):
            raise web.HTTPForbidden(text="CSRF validation failed")

    async def _guild(self, request, *, write=False):
        principal = self._principal(request)
        if write:
            self._csrf_check(request, principal)
        gid = request.match_info["guild"]
        guild = (await self._admin_guilds(principal)).get(gid)
        if guild is None:
            raise web.HTTPForbidden(text="Manage Server permission required")
        return principal, guild

    @staticmethod
    async def _json(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType(text="JSON request required")
        data = await request.json()
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(text="JSON object required")
        return data

    async def bootstrap(self, request):
        principal = self._principal(request)
        guilds = await self._admin_guilds(principal)
        selected = []
        for guild in guilds.values():
            cfg = self.bot.store.config(guild.id)
            selected.append({
                "id": str(guild.id), "name": guild.name,
                "members": guild.member_count,
                "channels": len(guild.channels), "roles": len(guild.roles),
                "bots": sum(m.bot for m in guild.members),
                "type": cfg["server_type"],
                "can_setup": bool(
                    self._can_setup(principal, guild) and guild.me and guild.me.guild_permissions.manage_roles
                ),
                "settings": {key:cfg[key] for key in SAFE_CONFIG},
                "open_rooms": self.bot.store.one("SELECT COUNT(*) n FROM rooms WHERE guild=?", (guild.id,))["n"],
                "open_tickets": self.bot.store.one("SELECT COUNT(*) n FROM tickets WHERE guild=? AND closed=0", (guild.id,))["n"],
                "can_manage_ai": principal["sid"] is None or str(guild.owner_id) == principal["actor"],
                "activity": self.bot.store.all(
                    "SELECT kind, detail, at FROM events WHERE guild=? "
                    "ORDER BY id DESC LIMIT 12", (guild.id,)
                ),
            })
        return web.json_response({
            "actor": principal["user"], "owner": principal["sid"] is None,
            "csrf": principal["csrf"], "guilds": selected,
            "ready": self.bot.is_ready()
        })

    @staticmethod
    def _channels(guild):
        channels = guild.channels
        return list(channels.values()) if isinstance(channels, dict) else list(channels)

    @staticmethod
    def _fingerprint(guild):
        data = sorted(
            (str(c.id), c.name, str(c.type), str(getattr(c, "category_id", None)))
            for c in DashboardV2._channels(guild)
        )
        roles = sorted((str(r.id), r.name) for r in guild.roles)
        return hashlib.sha256(
            json.dumps([data, roles], separators=(",", ":")).encode()
        ).hexdigest()

    def _plan(self, guild, theme, focus):
        return {
            "theme": theme, "title": "TOV4R Staff & Community",
            "categories": [], "roles": [name for _,name,_ in SETUP_ROLES] + [name for _,name,_,_ in TIERS] + ["TOV4R Verified","TOV4R • Gaming","TOV4R • Music","TOV4R • Movies"],
            "new_categories_estimate": 2, "new_channels_estimate": 8,
            "new_roles_estimate": sum(setup_role(self.bot,guild,key,name) is None for key,name,_ in SETUP_ROLES) + sum(reward_role(self.bot,guild,n) is None for n,_,_,_ in TIERS) + 4,
            "focus": False, "off_theme_archive_estimate": 0, "protected_channels": 0,
            "warnings": ["Upper-bound estimates for missing essential service channels and roles. Existing channels are not deleted or moved.",
                         "Server owner or Administrator setup. Verification gate preserves existing member access via a dedicated role and restricts new members. Admin and Moderator permissions remain manual.",
                         "Existing panel messages may be refreshed. Security alerts use private logs; voice XP remains opt-in."]
        }

    async def preview(self, request):
        principal, guild = await self._guild(request, write=True)
        if not self._can_setup(principal, guild):
            raise web.HTTPForbidden(text='Server owner or Administrator only for full setup')
        data = await self._json(request)
        theme = data.get("theme")
        focus = data.get("focus", False)
        if theme not in TEMPLATES or focus is not False:
            raise web.HTTPBadRequest(text="Invalid type or focus flag")
        self._prune()
        plan = self._plan(guild, theme, focus)
        plan_id = self._new_id()
        self.plans[plan_id] = {
            "at": time.time(), "actor": principal["actor"],
            "guild": str(guild.id), "theme": theme,
            "focus": focus, "fingerprint": self._fingerprint(guild)
        }
        plan["plan_id"] = plan_id
        return web.json_response(plan)

    async def apply(self, request):
        principal, guild = await self._guild(request, write=True)
        if not self._can_setup(principal, guild):
            raise web.HTTPForbidden(text='Server owner or Administrator only for full setup')
        data = await self._json(request)
        plan_id = data.get("plan_id")
        if not isinstance(plan_id, str) or len(plan_id) > 128:
            raise web.HTTPBadRequest(text="Valid plan required")
        plan = self.plans.pop(plan_id, None)
        if not plan or plan["at"] + PLAN_SECONDS < time.time():
            raise web.HTTPConflict(text="Preview expired; generate it again")
        if plan["guild"] != str(guild.id) or plan["actor"] != principal["actor"]:
            raise web.HTTPForbidden(text="Preview owner or server mismatch")
        if plan["fingerprint"] != self._fingerprint(guild):
            raise web.HTTPConflict(text="Server changed since preview; review again")
        from bot import VoicePanel, TicketPanel, RolePanel, safe_role, embed
        async with self.bot.locks[("setup", guild.id)]:
            # Refresh authorization after taking the same lock as slash setup.
            if principal['sid'] is not None:
                permitted = await self._admin_guilds(principal)
                if str(guild.id) not in permitted or not self._can_setup(principal, guild):
                    raise web.HTTPForbidden(text='Administrator permission no longer available')
            if plan["fingerprint"] != self._fingerprint(guild):
                raise web.HTTPConflict(text="Server changed during setup; preview again")
            try:
                summary = await provision_server(
                    self.bot, guild, plan["theme"],
                    voice_panel_factory=VoicePanel,
                    ticket_panel_factory=TicketPanel,
                    role_panel_factory=RolePanel,
                    safe_role_fn=safe_role, embed_factory=embed,
                    focus=plan["focus"], cleanup=False,
                )
                await self.bot.audit(
                    guild, "Web Setup Wizard",
                    "Template " + plan["theme"] + " by Discord user " +
                    principal["actor"] + ", focus=" + str(plan["focus"])
                )
            except discord.Forbidden:
                raise web.HTTPForbidden(text="Bot lacks a required Discord permission")
            except (discord.HTTPException, ValueError) as exc:
                LOG.warning("Wizard apply failed guild=%s cause=%s",
                            guild.id, type(exc).__name__)
                raise web.HTTPBadRequest(text="Setup could not finish: " + str(exc)[:300])
        return web.json_response({"ok": True, "result": summary})

    async def settings(self, request):
        principal, guild = await self._guild(request, write=True)
        data = await self._json(request)
        if not data or set(data) - SAFE_CONFIG:
            raise web.HTTPBadRequest(text="Unsupported or empty settings change")
        try:
            changes = validate_config(data)
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        if "ai_enabled" in changes and principal["sid"] is not None and str(guild.owner_id) != principal["actor"]:
            raise web.HTTPForbidden(text="Only the server owner can change AI access")
        old = self.bot.store.config(guild.id)
        self.bot.store.update(guild.id, changes)
        if any(key in changes and old[key] != changes[key] for key in ("levels", "voice_xp")):
            if hasattr(self.bot, "voice_previous"):
                self.bot.voice_previous = {k for k in self.bot.voice_previous if k[0] != guild.id}
        if "security_enabled" in changes and old["security_enabled"] != changes["security_enabled"]:
            if hasattr(self.bot, "security"):
                self.bot.security.clear(guild.id)
        await self.bot.audit(
            guild, "Web settings", "Updated: " + ", ".join(changes) +
            " by Discord user " + principal["actor"]
        )
        return web.json_response({"ok": True})

    async def restore(self, request):
        principal, guild = await self._guild(request, write=True)
        if not self._can_setup(principal, guild):
            raise web.HTTPForbidden(text="Server owner or Administrator only for layout restore")
        async with self.bot.locks[("setup", guild.id)]:
            result = await restore_server(self.bot, guild)
            await self.bot.audit(
                guild, "Web layout restore",
                str(len(result["restored"])) + " archived channels restored by " +
                principal["actor"]
            )
        return web.json_response({"ok": True, "result": result})

    async def logout(self, request):
        principal = self._principal(request)
        self._csrf_check(request, principal)
        if principal["sid"]:
            self.sessions.pop(principal["sid"], None)
        response = web.json_response({"ok": True})
        response.del_cookie("tov4r_session", path="/")
        return response


def add_dashboard_v2(app, bot):
    service = DashboardV2(bot)
    service.register(app)
    if not service.enabled:
        LOG.info("Discord OAuth dashboard login inactive: set "
                 "DISCORD_OAUTH_CLIENT_SECRET and DASHBOARD_BASE_URL")
    return service
