"""A plain status page for everyone at home: no login, only from your own networks.

    family_page:
      enabled: true
      servers: [big]               # optional, default: all
      allow_wake: true             # show a "Wake" button
      networks: [192.168.0.0/16]   # who may open it, default: private networks
      trusted_proxies: []          # a proxy in front of it whose X-Forwarded-For counts
      title: "Media server"

The page lives at ``/family`` on the dashboard port. It shows whether a server is
awake, starting or asleep, and wakes it with one tap. Nothing else: no history,
no settings, no client addresses.
"""

from __future__ import annotations

import html
import ipaddress
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable

from flask import Flask, Response, jsonify, request

from waiting_page import MARK

PRIVATE = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7", "fe80::/10")
CSRF_HEADER = "X-Requested-With"

TEXTS = {
    "en": {"title": "Servers at home", "up": "Awake", "waking": "Starting…", "down": "Asleep", "wake": "Wake",
           "woken": "Starting – this takes about {s} s.", "left": "about {s} s left",
           "since": "starting for {s} s", "longer": "takes longer than usual ({s} s) – almost there", "ready": "Ready!", "battery": "Power failure – no wakes",
           "forbidden": "This page is only available at home.", "error": "That did not work."},
    "de": {"title": "Server zu Hause", "up": "Wach", "waking": "Startet…", "down": "Schläft", "wake": "Wecken",
           "woken": "Startet – das dauert etwa {s} s.", "left": "noch etwa {s} s",
           "since": "startet seit {s} s", "longer": "dauert länger als sonst ({s} s) – gleich geschafft", "ready": "Bereit!", "battery": "Stromausfall – kein Wecken",
           "forbidden": "Diese Seite gibt es nur zu Hause.", "error": "Das hat nicht geklappt."},
}


class FamilyError(ValueError):
    pass


@dataclass(frozen=True)
class FamilyConfig:
    networks: tuple = ()
    servers: tuple[str, ...] = ()
    allow_wake: bool = True
    trusted_proxies: tuple = ()
    title: str = ""
    language: str = ""


def _nets(values: Any, where: str) -> tuple:
    if isinstance(values, str):
        values = [v for v in values.replace(",", " ").split() if v]
    out = []
    for v in values or []:
        try:
            out.append(ipaddress.ip_network(str(v).strip(), strict=False))
        except ValueError:
            raise FamilyError(f"{where}: '{v}' is not an IP address or network like 192.168.1.0/24") from None
    return tuple(out)


def parse_family(raw: Any, servers: dict) -> FamilyConfig | None:
    if not raw:
        return None
    if raw is True:
        raw = {"enabled": True}
    if not isinstance(raw, dict):
        raise FamilyError("family_page must be a mapping (enabled, servers, allow_wake, networks)")
    if not raw.get("enabled", True):
        return None
    keys = raw.get("servers") or []
    if isinstance(keys, str):
        keys = [k for k in keys.replace(",", " ").split() if k]
    keys = tuple(str(k).strip().lower() for k in keys)
    for k in keys:
        if k not in servers:
            raise FamilyError(f"family_page.servers: unknown server '{k}'")
    lang = str(raw.get("language") or "").lower()
    return FamilyConfig(
        networks=_nets(raw.get("networks"), "family_page.networks") or _nets(PRIVATE, ""),
        servers=keys, allow_wake=bool(raw.get("allow_wake", True)),
        trusted_proxies=_nets(raw.get("trusted_proxies"), "family_page.trusted_proxies"),
        title=str(raw.get("title") or "").strip()[:80], language=lang if lang in TEXTS else "")


def visitor_ip(cfg: FamilyConfig, remote: str, forwarded: str) -> str:
    """The visitor's address; X-Forwarded-For only counts from a trusted proxy."""
    def trusted(ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(addr in n for n in cfg.trusted_proxies)

    ip = remote or ""
    if forwarded and trusted(ip):
        for hop in reversed([h.strip() for h in forwarded.split(",") if h.strip()]):
            ip = hop
            if not trusted(hop):
                break
    return ip


def allowed(cfg: FamilyConfig, ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return any(addr in n for n in cfg.networks)


def register_family(app: Flask, state: Any, get_automation: Callable[[], Any]) -> None:
    pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="family")

    def config() -> FamilyConfig | None:
        return state.cfg.family_page

    def lang(cfg: FamilyConfig) -> str:
        if cfg.language:
            return cfg.language
        accept = (request.headers.get("Accept-Language") or "").lower()
        if accept.startswith("de"):
            return "de"
        return state.cfg.notifications.language if state.cfg.notifications.language in TEXTS else "en"

    def guard() -> tuple[FamilyConfig | None, str, Response | None]:
        cfg = config()
        if not cfg:
            return None, "", Response("not found\n", 404, mimetype="text/plain")
        ip = visitor_ip(cfg, request.remote_addr or "", request.headers.get("X-Forwarded-For", ""))
        if not allowed(cfg, ip):
            return cfg, ip, Response(TEXTS[lang(cfg)]["forbidden"] + "\n", 403, mimetype="text/plain")
        return cfg, ip, None

    def servers(cfg: FamilyConfig) -> list[dict]:
        scfg, wakers = state.snapshot()
        keys = [k for k in (cfg.servers or tuple(scfg.servers)) if k in scfg.servers]
        probes = {}
        for k in keys:
            services = scfg.services_of(k)
            if services:
                # Awake as soon as one service answers, like the dashboard: a single stopped
                # service must not make a running server look asleep.
                probes[k] = [pool.submit(wakers[k].service_up, s, 0.6) for s in services]
        out = []
        for k in keys:
            w = wakers[k]
            up = any([p.result() for p in probes[k]]) if k in probes else bool(getattr(get_automation(), "up", {}).get(k))
            waking = not up and bool(w.waiting or w._background)
            out.append({"key": k, "name": scfg.servers[k].name,
                        "state": "up" if up else ("waking" if waking else "down"),
                        "started_at": w.last_wake_at if waking else None,
                        "typical": state.typical_boot(k)})
        return out

    @app.get("/family")
    def family_page():
        cfg, _ip, denied = guard()
        if denied:
            return denied
        lng = lang(cfg)
        return Response(render_page(cfg, lng, servers(cfg), state.on_battery), mimetype="text/html")

    @app.get("/family/state")
    def family_state():
        cfg, _ip, denied = guard()
        if denied:
            return denied
        return jsonify(ok=True, servers=servers(cfg), on_battery=bool(state.on_battery), now=time.time())

    @app.post("/family/wake/<key>")
    def family_wake(key: str):
        cfg, ip, denied = guard()
        if denied:
            return denied
        if request.headers.get(CSRF_HEADER) != "wake-family":
            return jsonify(ok=False, error="Missing request header"), 403
        key = key.lower()
        if not cfg.allow_wake or key not in (cfg.servers or tuple(state.cfg.servers)) or key not in state.cfg.servers:
            return jsonify(ok=False, error="not allowed"), 403
        if state.on_battery:
            return jsonify(ok=False, error="on battery"), 409
        state.audit(f"family:{ip}", "wake", key)
        state.note_activity(key)
        state.wake_server(key, source="family", client=ip)
        return jsonify(ok=True, typical=state.typical_boot(key)), 202


def render_page(cfg: FamilyConfig, lang: str, servers: list[dict], on_battery: bool) -> str:
    tx = TEXTS[lang]
    title = html.escape(cfg.title or tx["title"])
    data = json.dumps({"servers": servers, "texts": tx, "allowWake": cfg.allow_wake, "battery": on_battery})
    data = data.replace("<", "\\u003c")
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --gradient:linear-gradient(100deg,#22c5cf,#4ff0b8);
  --bg:#0d1113; --glow1:rgba(45,216,193,.30); --glow2:rgba(29,127,122,.55); --card:rgba(255,255,255,.065); --line:rgba(255,255,255,.14); --text:#fff; --muted:rgba(255,255,255,.68); --track:rgba(255,255,255,.14); --up:#8fe3a6; --wake:#ffc27a; --bad:#ff8a80; }}
@media (prefers-color-scheme: light) {{ :root {{ --bg:#eef5f4; --glow1:rgba(45,216,193,.28); --glow2:rgba(79,240,184,.30); --card:rgba(255,255,255,.82); --line:rgba(11,60,55,.16); --text:#10211f; --muted:#51645f; --track:rgba(11,60,55,.12); --up:#1a7a3c; --wake:#96580a; --bad:#bf3630; }} }}
html {{ background:var(--bg); }}
* {{ box-sizing: border-box; }}
body {{ margin:0; min-height:100vh; font:17px/1.45 "Hanken Grotesk",Inter,Roboto,system-ui,sans-serif; background:radial-gradient(640px 520px at 6% 4%,var(--glow1),transparent),radial-gradient(1000px 560px at 100% -8%,var(--glow2),transparent) fixed; color:var(--text); -webkit-font-smoothing:antialiased; }}
main {{ max-width:520px; margin:0 auto; padding:28px 18px 40px; }}
.mark {{ display:block; width:42px; height:42px; border-radius:11px; box-shadow:0 0 26px rgba(45,216,193,.45); }}
h1 {{ font-size:40px; line-height:1.05; letter-spacing:-.035em; font-weight:700; margin:34px 0 20px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:16px; padding:18px; margin-bottom:12px; box-shadow:0 8px 24px rgba(0,0,0,.18); }}
.row {{ display:flex; align-items:center; justify-content:space-between; gap:12px; }}
.name {{ font-weight:650; font-size:1.2rem; letter-spacing:-.02em; }}
.state {{ display:flex; align-items:center; gap:12px; color:var(--muted); margin:6px 0 0 4px; }}
.dot {{ --c:var(--muted); width:8px; height:8px; border-radius:50%; background:var(--c); box-shadow:0 0 0 4px color-mix(in srgb,var(--c) 25%,transparent); flex:none; }}
.up .dot {{ --c:#36e2c4; }} .waking .dot {{ --c:var(--wake); animation:pulse 1.2s infinite; }}
@keyframes pulse {{ 50% {{ opacity:.35; }} }}
button {{ font:inherit; font-weight:600; border:0; border-radius:12px; min-height:46px; padding:0 20px; background:var(--gradient); color:#0b1f1d; cursor:pointer; min-width:110px; }}
button[disabled] {{ opacity:.45; cursor:default; }}
.bar {{ height:6px; border-radius:3px; background:var(--track); margin-top:14px; overflow:hidden; }}
.bar i {{ display:block; height:100%; border-radius:3px; background:var(--gradient); width:0; transition:width .8s linear; }}
.note {{ color:var(--muted); font-size:.95rem; margin-top:8px; }}
.note.ready {{ color:var(--up); font-weight:600; }}
.bar i.indef {{ width:35%; animation:slide 1.4s ease-in-out infinite; }}
@keyframes slide {{ 0% {{ margin-left:-35%; }} 100% {{ margin-left:100%; }} }}
.battery {{ background:var(--card); border:1px solid var(--bad); color:var(--bad); border-radius:16px; padding:12px 16px; margin-bottom:12px; }}
</style></head>
<body><main>{MARK}<h1>{title}</h1><div id="battery"></div><div id="list"></div></main>
<script>
const D = {data};
const tx = D.texts;
const justUp = {{}};
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}})[c]);
function render() {{
  document.getElementById("battery").innerHTML = D.battery ? `<div class="battery">${{esc(tx.battery)}}</div>` : "";
  document.getElementById("list").innerHTML = D.servers.map((s) => {{
    let extra = "";
    if (s.state === "waking" && s.started_at) {{
      const el = Math.max(0, Date.now() / 1000 - s.started_at);
      if (s.typical) {{
        const pct = Math.min(97, el / s.typical * 100), left = Math.round(s.typical - el);
        const note = left > 0 ? tx.left.replace("{{s}}", left) : tx.longer.replace("{{s}}", Math.round(el));
        extra = `<div class="bar"><i style="width:${{pct}}%"></i></div><div class="note">${{esc(note)}}</div>`;
      }} else {{
        extra = `<div class="bar"><i class="indef"></i></div><div class="note">${{esc(tx.since.replace("{{s}}", Math.round(el)))}}</div>`;
      }}
    }} else if (s.state === "up" && justUp[s.key] && Date.now() - justUp[s.key] < 15000) {{
      extra = `<div class="note ready">${{esc(tx.ready)}}</div>`;
    }}
    const btn = D.allowWake && s.state === "down" && !D.battery ? `<button data-k="${{esc(s.key)}}">${{esc(tx.wake)}}</button>` : "";
    return `<div class="card ${{s.state}}"><div class="row"><div><div class="name">${{esc(s.name)}}</div>
      <div class="state"><span class="dot"></span>${{esc(tx[s.state])}}</div></div>${{btn}}</div>${{extra}}</div>`;
  }}).join("");
  document.querySelectorAll("button[data-k]").forEach((b) => b.addEventListener("click", () => wake(b)));
}}
async function wake(b) {{
  b.disabled = true;
  try {{
    const r = await fetch("family/wake/" + encodeURIComponent(b.dataset.k), {{ method: "POST", headers: {{ "X-Requested-With": "wake-family" }} }});
    if (!r.ok) throw new Error();
    const s = D.servers.find((x) => x.key === b.dataset.k);
    if (s) {{ s.state = "waking"; s.started_at = Date.now() / 1000; }}
    render();
  }} catch (e) {{ b.disabled = false; alert(tx.error); }}
}}
async function refresh() {{
  try {{
    const r = await fetch("family/state", {{ cache: "no-store" }});
    if (r.ok) {{
      const d = await r.json();
      d.servers.forEach((s) => {{
        const old = D.servers.find((x) => x.key === s.key);
        if (old && old.state === "waking" && s.state === "up") justUp[s.key] = Date.now();
      }});
      D.servers = d.servers; D.battery = d.on_battery; render();
    }}
  }} catch (e) {{ /* offline for a moment */ }}
}}
render();
setInterval(refresh, 4000);
// smooth countdown between two refreshes
setInterval(() => {{ if (D.servers.some((s) => s.state === "waking")) render(); }}, 1000);
</script></body></html>"""
