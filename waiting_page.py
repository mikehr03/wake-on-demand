"""Small self-refreshing page shown to browsers while a server wakes up."""

from __future__ import annotations

import html
import json
import time
from typing import Any, Mapping

TEXTS = {
    "en": {
        "title": "Waking {service}…",
        "lead": "{server} is starting. This page reloads by itself as soon as {service} is ready.",
        "elapsed": "Waiting for",
        "usually": "Usually takes about {seconds} s.",
        "left": "About {seconds} s left",
        "almost": "Almost there…",
        "slow": "This is taking longer than usual.",
        "failed": "{server} did not answer within {seconds} s.",
        "retry": "Try again",
        "quiet_title": "{service} is sleeping",
        "quiet_lead": "{server} is in its quiet hours ({hours}) and is not woken automatically.",
        "reload": "Reload",
    },
    "de": {
        "title": "{service} wird geweckt…",
        "lead": "{server} startet gerade. Die Seite lädt automatisch neu, sobald {service} bereit ist.",
        "elapsed": "Wartezeit",
        "usually": "Dauert normalerweise etwa {seconds} s.",
        "left": "Noch etwa {seconds} s",
        "almost": "Gleich geschafft…",
        "slow": "Das dauert länger als sonst.",
        "failed": "{server} hat nicht innerhalb von {seconds} s geantwortet.",
        "retry": "Erneut versuchen",
        "quiet_title": "{service} schläft",
        "quiet_lead": "{server} hat gerade Ruhezeit ({hours}) und wird nicht automatisch geweckt.",
        "reload": "Neu laden",
    },
}


# The wake-on-demand icon, shown unless an own logo is set.
MARK = '<svg class="mark" viewBox="0 0 512 512" aria-hidden="true"><defs><linearGradient id="t" x1="0" y1=".2" x2="1" y2=".8"><stop stop-color="#22c5cf"/><stop offset="1" stop-color="#4ff0b8"/></linearGradient></defs><rect width="512" height="512" rx="134" fill="url(#t)"/><g transform="translate(256 270) scale(1.72)" fill="#0b1f1d"><path transform="rotate(14)" d="M60-80A100 100 0 1 1-60-80A82 82 0 1 0 60-80Z"/><rect x="-14" y="-112" width="28" height="106" rx="14"/></g></svg>'


def is_browser_navigation(headers: Mapping[str, str]) -> bool:
    """True for a top-level page load in a browser (not an app, API call or asset)."""
    method = (headers.get("X-Forwarded-Method") or headers.get("X-Original-Method") or "GET").upper()
    if method != "GET":
        return False
    mode, dest = headers.get("Sec-Fetch-Mode"), headers.get("Sec-Fetch-Dest")
    if mode or dest:
        return mode == "navigate" and dest in (None, "", "document")
    return "text/html" in (headers.get("Accept") or "")


def _js(text: str) -> str:
    """A JS string literal that is safe inside a <script> element."""
    return json.dumps(html.unescape(text)).replace("</", "<\\/")


def pick_language(headers: Mapping[str, str]) -> str:
    for part in (headers.get("Accept-Language") or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in TEXTS:
            return code
    return "en"


def _fmt_quiet(windows: Any) -> str:
    """The window(s) active right now, e.g. 'mon-fri 22:00–06:00'."""
    if not windows:
        return ""
    now = time.localtime()
    active = [w for w in windows if w.contains(now)] or list(windows)
    out = []
    for w in active:
        days, _, span = str(w).rpartition(" ")
        out.append(f"{days} {span.replace('-', '–')}".strip())
    return ", ".join(out)


def render_waiting_page(headers: Mapping[str, str], svc: Any, server: Any, *,
                        started_at: float | None = None, typical: float | None = None,
                        quiet: bool = False, cfg: Any = None) -> str:
    lang = pick_language(headers)
    t = TEXTS[lang]
    e = html.escape
    names = {"service": e(svc.name), "server": e(server.name)}
    own_title = e(getattr(cfg, "waiting_title", "") or "").replace("{service}", names["service"]) \
        .replace("{server}", names["server"])
    own_text = e(getattr(cfg, "waiting_text", "") or "").replace("{service}", names["service"]) \
        .replace("{server}", names["server"])
    logo = getattr(cfg, "waiting_logo", "") or ""
    logo_html = f'<img class="logo" src="{e(logo)}" alt="">' if logo else MARK
    elapsed = max(0, int(time.time() - started_at)) if started_at else 0
    if quiet:
        title = t["quiet_title"].format(**names)
        body = f"""<p>{t["quiet_lead"].format(**names, hours=e(_fmt_quiet(server.quiet_hours)))}</p>
<button onclick="location.reload()">{t["reload"]}</button>"""
        script = ""
    else:
        title = own_title or t["title"].format(**names)
        usually = f'<p class="muted">{t["usually"].format(seconds=round(typical))}</p>' if typical else ""
        body = f"""<p>{own_text or t["lead"].format(**names)}</p>
<div class="bar"><div id="fill"></div></div>
<p class="elapsed">{t["elapsed"]}: <b id="sec">{elapsed}</b> s<span id="left" class="left"></span></p>
{usually}
<p class="muted" id="state"></p>
<button id="retry" hidden onclick="location.reload()">{t["retry"]}</button>"""
        script = f"""<script>
(function () {{
  var start = Date.now() - {elapsed} * 1000, timeout = {float(server.timeout)}, typical = {float(typical or 0)};
  var sec = document.getElementById("sec"), fill = document.getElementById("fill"), state = document.getElementById("state");
  var left = document.getElementById("left"), LEFT = {_js(t["left"])}, ALMOST = {_js(t["almost"])};
  function tick() {{
    var s = (Date.now() - start) / 1000;
    sec.textContent = Math.floor(s);
    // Eases towards 95 % around the usual boot time, so a slow boot never looks "done".
    var p = typical ? Math.min(95, s < typical ? s / typical * 90 : 90 + 5 * (1 - Math.exp(-(s - typical) / typical)))
                    : Math.min(100, s / timeout * 100);
    fill.style.width = p + "%";
    if (typical) left.textContent = s < typical - 2 ? " · " + LEFT.replace("{{seconds}}", Math.ceil(typical - s)) : " · " + ALMOST;
    if (s > timeout) {{
      state.textContent = {_js(t["failed"].format(**names, seconds=round(server.timeout)))};
      document.getElementById("retry").hidden = false;
      return;
    }}
    if (typical && s > typical * 1.5) state.textContent = {_js(t["slow"])};
    setTimeout(tick, 250);
  }}
  tick();
  // Each reload goes through the proxy again: once the service is up, it simply loads.
  function poll() {{ if ((Date.now() - start) / 1000 <= timeout) location.reload(); }}
  setTimeout(poll, 3000);
}})();
</script>"""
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
body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center; background:radial-gradient(640px 520px at 6% 4%,var(--glow1),transparent),radial-gradient(1000px 560px at 100% -8%,var(--glow2),transparent) fixed; color:var(--text);
  font:15px/1.5 "Hanken Grotesk",Inter,Roboto,system-ui,sans-serif; -webkit-font-smoothing:antialiased; }}
main {{ background:var(--card); border:1px solid var(--line); padding:28px; border-radius:20px; max-width:440px; box-sizing:border-box; width:calc(100% - 32px); box-shadow:0 8px 24px rgba(0,0,0,.18); }}
h1 {{ font-size:28px; line-height:1.15; letter-spacing:-.03em; font-weight:700; margin:0 0 10px; }} .muted {{ color:var(--muted); font-size:13px; }}
.mark {{ display:block; width:46px; height:46px; margin:0 0 20px; border-radius:12px; box-shadow:0 0 26px rgba(45,216,193,.45); }}
.bar {{ height:6px; background:var(--track); border-radius:3px; overflow:hidden; margin:20px 0 10px; }}
#fill {{ height:100%; width:0; border-radius:3px; background:var(--gradient); transition:width .25s linear; }}
.elapsed {{ margin:0; font-variant-numeric:tabular-nums; }} .left {{ color:var(--muted); }}
.logo {{ display:block; max-height:56px; max-width:180px; margin:0 0 18px; }}
button {{ font:inherit; font-weight:600; margin-top:12px; min-height:42px; padding:0 18px; border-radius:12px; border:0; background:var(--gradient); color:#0b1f1d; cursor:pointer; }}
</style></head>
<body><main>{logo_html}<h1>{title}</h1>{body}</main>{script}</body></html>"""
