"""Jobs: a fixed list of steps for one server, e.g. the nightly media import::

    jobs:
      import:
        name: Night import
        server: big
        schedule: "daily 03:00"          # optional, like wake_schedule; also "Run now" and the API
        cheapest: {window: "00:00-06:00", hours: 2}   # optional: the cheapest 2 h of that window
        on_error: stay                   # stay (default) or sleep: put the server back to sleep
        steps:
          - wake                         # wake and wait until a service answers
          - command: "mountpoint -q /mnt/media"    # over SSH (sleep: ssh settings); exit 0 = ok
          - sabnzbd: {url: http://192.168.1.20:8080, api_key: "...", action: resume_pp}
          - wait_idle:                   # until these busy checks say "idle" (default: the server's)
              checks:
                - {type: sabnzbd, url: http://192.168.1.20:8080, api_key: "..."}
                - {type: sonarr, url: http://192.168.1.50:8989, api_key: "..."}
              timeout_minutes: 240
          - sabnzbd: {url: http://192.168.1.20:8080, api_key: "...", action: pause_pp}
          - sleep

A job can start other jobs when it finished without error: ``then: [backup]`` (e.g. first the
import, then the offsite backup). TEMPLATES holds ready-made jobs for the dashboard.

Other steps: ``http: {url, method, headers, body, expect}``, ``homeassistant: {service,
entity_id, data}`` and ``wait: 60`` (seconds). ``optional: true`` on a step lets the job
go on when it fails. While a job runs, auto-sleep leaves its server alone.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

import busy as busy_mod
import power
import prices
import timeplan

if TYPE_CHECKING:  # pragma: no cover
    from app import State

LOG = logging.getLogger("wake-on-demand")
STEP_TYPES = ("wake", "sleep", "command", "http", "sabnzbd", "homeassistant", "wait", "wait_idle")
SAB_ACTIONS = ("resume_pp", "pause_pp", "resume", "pause")
LOG_LINES = 50


class JobError(ValueError):
    pass


@dataclass(frozen=True)
class Step:
    type: str
    args: dict = field(default_factory=dict, hash=False, compare=False)
    optional: bool = False
    label: str = ""

    def describe(self) -> str:
        if self.label:
            return self.label
        a = self.args
        if self.type == "command":
            return f"command: {a['command']}"
        if self.type == "http":
            return f"{a['method']} {a['url']}"
        if self.type == "sabnzbd":
            return f"SABnzbd {a['action']}"
        if self.type == "homeassistant":
            return f"{a['service']}" + (f" {a['entity_id']}" if a.get("entity_id") else "")
        if self.type == "wait":
            return f"wait {a['seconds']:g} s"
        if self.type == "wait_idle":
            return f"wait until idle (max {a['timeout_minutes']:g} min)"
        return self.type


@dataclass(frozen=True)
class Job:
    key: str
    name: str
    server: str
    steps: tuple[Step, ...]
    schedule: tuple[timeplan.Point, ...] = ()
    on_error: str = "stay"
    cheapest: prices.Cheapest | None = None
    then: tuple[str, ...] = ()       # jobs to start after a run without error


# Ready-made jobs for the dashboard ("Add from template"). SERVER is replaced by the chosen server.
TEMPLATES: dict[str, dict] = {
    "night_import": {
        "name": "Night import",
        "description": "Wake at night, let SABnzbd post-process, wait until SABnzbd, Sonarr and Radarr are idle, sleep.",
        "job": {"name": "Night import", "server": "SERVER", "schedule": "daily 03:00", "on_error": "sleep",
                "steps": ["wake", {"command": "mountpoint -q /mnt/media"},
                          {"sabnzbd": {"url": "http://SABNZBD:8080", "api_key": "KEY", "action": "resume_pp"}},
                          {"wait_idle": {"checks": [{"type": "sabnzbd", "url": "http://SABNZBD:8080", "api_key": "KEY"},
                                                    {"type": "sonarr", "url": "http://SONARR:8989", "api_key": "KEY"},
                                                    {"type": "radarr", "url": "http://RADARR:7878", "api_key": "KEY"}],
                                         "timeout_minutes": 240}},
                          {"sabnzbd": {"url": "http://SABNZBD:8080", "api_key": "KEY", "action": "pause_pp"}},
                          "sleep"]},
    },
    "offsite_backup": {
        "name": "Offsite backup",
        "description": "Wake once a week, run restic (or rsync) to the offsite target, check it, sleep.",
        "job": {"name": "Offsite backup", "server": "SERVER", "schedule": "sun 04:00", "on_error": "sleep",
                "steps": ["wake", {"command": "restic backup /data --tag offsite", "name": "restic backup"},
                          {"command": "restic check", "optional": True}, "sleep"]},
    },
    "update_window": {
        "name": "Update window",
        "description": "Wake on Saturday morning, install updates, pull new containers, check the service, sleep.",
        "job": {"name": "Update window", "server": "SERVER", "schedule": "sat 05:00", "on_error": "stay",
                "steps": ["wake", {"command": "sudo -n apt-get update -q && sudo -n apt-get -y -q upgrade",
                                   "name": "apt upgrade"},
                          {"command": "cd /opt/stack && docker compose pull -q && docker compose up -d",
                           "name": "docker compose pull", "optional": True},
                          {"wait": 120}, {"http": {"url": "http://SERVER_IP:8096/health"}}, "sleep"]},
    },
    "jellyfin_scan": {
        "name": "Scan the Jellyfin library",
        "description": "Let Jellyfin scan its library, give it time, then sleep. Chain it after the night import: "
                       "remove sleep there and add then: [jellyfin_scan].",
        "job": {"name": "Jellyfin library scan", "server": "SERVER", "on_error": "sleep",
                "steps": ["wake",
                          {"http": {"url": "http://JELLYFIN:8096/Library/Refresh", "method": "POST",
                                    "headers": {"X-Emby-Token": "JELLYFIN_API_KEY"}, "expect": 204},
                           "name": "Jellyfin: scan library"},
                          {"wait": 900, "name": "give the scan 15 minutes"}, "sleep"]},
    },
    "zfs_scrub": {
        "name": "ZFS scrub in the cheapest hours",
        "description": "Scrub the pool once a night in the cheapest 3 hours between midnight and 7, then sleep.",
        "job": {"name": "ZFS scrub", "server": "SERVER", "cheapest": {"window": "00:00-07:00", "hours": 3},
                "steps": ["wake", {"command": "zpool scrub -w tank", "name": "zpool scrub"}, "sleep"]},
    },
}


def templates(server: str = "SERVER") -> list[dict]:
    """The templates as YAML snippets for one server."""
    import yaml

    def fill(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fill(x) for x in v]
        return server if v == "SERVER" else v

    out = []
    for key, t in TEMPLATES.items():
        job = fill(t["job"])
        out.append({"key": key, "name": t["name"], "description": t["description"], "job": job,
                    "yaml": yaml.safe_dump({key: job}, sort_keys=False, allow_unicode=True,
                                           default_flow_style=False)})
    return out


def _url(value: Any, where: str) -> str:
    url = str(value or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise JobError(f"{where}.url must start with http:// or https://")
    return url


def _num(value: Any, where: str, default: float, low: float = 0) -> float:
    try:
        n = float(default if value in (None, "") else value)
    except (TypeError, ValueError):
        raise JobError(f"{where} must be a number") from None
    if n < low:
        raise JobError(f"{where} must be at least {low:g}")
    return n


def parse_step(raw: Any, where: str, server: Any) -> Step:
    if isinstance(raw, str):
        raw = {raw.strip().lower(): {}}
    if not isinstance(raw, dict):
        raise JobError(f"{where} must be a step like 'wake' or {{command: ...}}")
    optional = bool(raw.get("optional", False))
    label = str(raw.get("name") or "").strip()[:80]
    kinds = [k for k in raw if k in STEP_TYPES]
    if len(kinds) != 1:
        raise JobError(f"{where} needs exactly one of: {', '.join(STEP_TYPES)}")
    kind = kinds[0]
    v = raw[kind]
    w = f"{where}.{kind}"
    args: dict[str, Any] = {}
    if kind in ("wake", "sleep"):
        if kind == "sleep" and not server.sleep:
            raise JobError(f"{where}: step sleep needs a sleep method on server {server.key}")
    elif kind == "command":
        cmd = str(v.get("command") if isinstance(v, dict) else v or "").strip()
        if not cmd:
            raise JobError(f"{w} needs a command")
        if not (server.sleep and server.sleep.method == "ssh"):
            raise JobError(f"{where}: step command uses SSH – server {server.key} needs sleep.method ssh")
        args = {"command": cmd}
    elif kind == "http":
        v = v if isinstance(v, dict) else {"url": v}
        method = str(v.get("method") or "GET").upper()
        if method not in ("GET", "POST", "PUT", "DELETE"):
            raise JobError(f"{w}.method must be GET, POST, PUT or DELETE")
        headers = v.get("headers") or {}
        if not isinstance(headers, dict):
            raise JobError(f"{w}.headers must be a mapping")
        body = v.get("body")
        args = {"url": _url(v.get("url"), w), "method": method,
                "headers": {str(k): str(x) for k, x in headers.items()},
                "body": body if isinstance(body, (dict, list)) else (str(body) if body is not None else None),
                "expect": int(_num(v.get("expect"), f"{w}.expect", 0))}
    elif kind == "sabnzbd":
        if not isinstance(v, dict) or not v.get("api_key"):
            raise JobError(f"{w} needs url, api_key and action")
        action = str(v.get("action") or "").strip().lower()
        if action not in SAB_ACTIONS:
            raise JobError(f"{w}.action must be one of {', '.join(SAB_ACTIONS)}")
        args = {"url": _url(v.get("url"), w), "api_key": str(v["api_key"]), "action": action}
    elif kind == "homeassistant":
        if not isinstance(v, dict) or "." not in str(v.get("service") or ""):
            raise JobError(f"{w}.service is required, e.g. script.turn_on")
        data = v.get("data") or {}
        if not isinstance(data, dict):
            raise JobError(f"{w}.data must be a mapping")
        args = {"service": str(v["service"]).strip(), "entity_id": str(v.get("entity_id") or "").strip(),
                "data": data}
    elif kind == "wait":
        secs = v.get("seconds") if isinstance(v, dict) else v
        args = {"seconds": _num(secs, f"{w}", 0, 1)}
        if args["seconds"] > 6 * 3600:
            raise JobError(f"{w} can be at most 6 hours")
    else:   # wait_idle
        v = v if isinstance(v, dict) else {}
        try:
            checks = busy_mod.parse_busy(v.get("checks"), f"{w}.checks") if v.get("checks") else ()
        except power.PowerError as err:
            raise JobError(str(err)) from None
        if not checks and not server.busy_checks:
            raise JobError(f"{w} needs checks (or busy_checks on server {server.key})")
        args = {"checks": checks, "timeout_minutes": _num(v.get("timeout_minutes"), f"{w}.timeout_minutes", 240, 1),
                "interval_seconds": _num(v.get("interval_seconds"), f"{w}.interval_seconds", 60, 5),
                "idle_checks": int(_num(v.get("idle_checks"), f"{w}.idle_checks", 2, 1))}
    return Step(kind, args, optional, label)


def parse_jobs(raw: Any, servers: dict) -> dict[str, Job]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise JobError("jobs must be a mapping of job keys to jobs")
    out: dict[str, Job] = {}
    for key, j in raw.items():
        k = str(key).strip().lower()
        where = f"jobs.{k}"
        if not k or not k.replace("_", "").replace("-", "").isalnum():
            raise JobError(f"{where}: job keys may use letters, digits, - and _")
        if not isinstance(j, dict):
            raise JobError(f"{where} must be a mapping with server and steps")
        server = servers.get(str(j.get("server") or "").strip().lower())
        if not server:
            raise JobError(f"{where}.server must be one of {', '.join(servers) or '(none)'}")
        steps = j.get("steps")
        if not isinstance(steps, list) or not steps:
            raise JobError(f"{where}.steps must be a list of steps")
        on_error = str(j.get("on_error") or "stay").strip().lower()
        if on_error not in ("stay", "sleep"):
            raise JobError(f"{where}.on_error must be stay or sleep")
        if on_error == "sleep" and not server.sleep:
            raise JobError(f"{where}.on_error sleep needs a sleep method on server {server.key}")
        try:
            schedule = timeplan.parse_points(j.get("schedule"), f"{where}.schedule")
            cheapest = prices.parse_cheapest(j.get("cheapest"), f"{where}.cheapest")
        except (timeplan.RuleError, prices.PriceError) as err:
            raise JobError(str(err)) from None
        then = j.get("then") or []
        if isinstance(then, str):
            then = [t for t in then.replace(",", " ").split() if t]
        if not isinstance(then, list):
            raise JobError(f"{where}.then must be a job key or a list of job keys")
        out[k] = Job(k, str(j.get("name") or k).strip()[:80], server.key,
                     tuple(parse_step(s, f"{where}.steps[{i}]", server) for i, s in enumerate(steps)),
                     schedule, on_error, cheapest, tuple(str(t).strip().lower() for t in then))
    for k, job in out.items():
        for t in job.then:
            if t not in out:
                raise JobError(f"jobs.{k}.then: unknown job {t}")
            if t == k:
                raise JobError(f"jobs.{k}.then: a job cannot start itself")
    # no cycles: import → backup → import would never end
    def visit(k: str, path: tuple) -> None:
        for t in out[k].then:
            if t in path:
                raise JobError(f"jobs: the chain {' → '.join(path + (t,))} is a loop")
            visit(t, path + (t,))
    for k in out:
        visit(k, (k,))
    return out


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #
class StepFailed(Exception):
    pass


class Cancelled(Exception):
    pass


@dataclass
class Run:
    job: str
    source: str
    started: float
    status: str = "running"          # running | ok | error | cancelled
    step: int = 0
    steps: int = 0
    current: str = ""
    finished: float | None = None
    message: str = ""
    log: list[dict] = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict:
        return {"status": self.status, "source": self.source, "started": self.started, "finished": self.finished,
                "step": self.step, "steps": self.steps, "current": self.current, "message": self.message,
                "log": self.log[-LOG_LINES:]}


class JobRunner:
    def __init__(self, state: "State") -> None:
        self.state = state
        self.runs: dict[str, Run] = {}
        self._lock = threading.Lock()
        # Tests replace these to run without waiting.
        self.sleep: Callable[[float], None] = time.sleep
        self.clock: Callable[[], float] = time.time
        # Price forecast (start, end, price) slots; the background loop sets this.
        self.forecast: Callable[[], list] = lambda: []

    # -- queries ------------------------------------------------------------- #
    def running(self, key: str) -> bool:
        r = self.runs.get(key)
        return bool(r and r.status == "running")

    def running_on(self, server: str) -> list[str]:
        jobs = self.state.cfg.jobs
        return [k for k, r in self.runs.items() if r.status == "running" and k in jobs and jobs[k].server == server]

    def last(self, key: str) -> dict | None:
        r = self.runs.get(key)
        if r:
            return r.public()
        try:
            return json.loads(self.state.events.kv_get(f"job:{key}", "") or "null")
        except ValueError:
            return None

    def info(self) -> dict:
        cfg = self.state.cfg
        out = {}
        for key, job in cfg.jobs.items():
            from automation import next_point
            nxt = next_point(job.schedule, time.time()) if job.schedule else None
            cheap = self.cheapest_plan(job, time.time()) if job.cheapest else None
            if cheap and (nxt is None or cheap["start"] < nxt):
                nxt = cheap["start"]
            out[key] = {"name": job.name, "server": job.server, "steps": [s.describe() for s in job.steps],
                        "schedule": [str(p) for p in job.schedule] + ([str(job.cheapest)] if job.cheapest else []),
                        "next_run": nxt, "cheapest": cheap, "then": list(job.then),
                        "running": self.running(key), "last": self.last(key)}
        return out

    def cheapest_plan(self, job: Job, now: float) -> dict | None:
        """When the job runs in its current or next window (cheapest stretch, or the window start)."""
        try:
            start, ws, we, from_forecast = prices.plan(job.cheapest, self.forecast() or [], now)
        except prices.PriceError:
            return None
        if self.state.events.kv_get(f"job:cheap:{job.key}") == str(round(ws)):
            # this window's run is done: show the next one
            try:
                start, ws, we, from_forecast = prices.plan(job.cheapest, self.forecast() or [], we + 1)
            except prices.PriceError:
                return None
        slots = self.forecast() or []
        price = prices.block_price(slots, start, start + job.cheapest.hours * 3600) if from_forecast else None
        return {"start": start, "window_start": ws, "window_end": we, "forecast": from_forecast,
                "price": round(price, 4) if price is not None else None}

    # -- control ------------------------------------------------------------- #
    def start(self, key: str, source: str, *, wait: bool = False) -> tuple[bool, str]:
        job = self.state.cfg.jobs.get(key)
        if not job:
            return False, "Unknown job"
        with self._lock:
            if self.running(key):
                return False, "Job is already running"
            run = Run(key, source, self.clock(), steps=len(job.steps))
            self.runs[key] = run
        LOG.info("Job %s started (%s)", job.name, source)
        self.state._emit("job", job.server, job=key, status="running")
        server = self.state.cfg.servers.get(job.server)
        self.state.notifier.notify("job_started", job=job.name, server=server.name if server else job.server,
                                   source=source, job_key=key, server_key=job.server)
        t = threading.Thread(target=self._run, args=(job, run), daemon=True, name=f"job-{key}")
        t.start()
        if wait:
            t.join()
        return True, ""

    def cancel(self, key: str) -> bool:
        r = self.runs.get(key)
        if not r or r.status != "running":
            return False
        r.cancel.set()
        return True

    def maybe_scheduled(self, since: float, now: float) -> None:
        for key, job in self.state.cfg.jobs.items():
            if job.schedule and timeplan.due_points(job.schedule, since, now) and not self.running(key):
                self.start(key, "schedule")
            if job.cheapest:
                self._maybe_cheapest(job, now)

    def _maybe_cheapest(self, job: Job, now: float) -> None:
        try:
            start, ws, we, from_forecast = prices.plan(job.cheapest, self.forecast() or [], now)
        except prices.PriceError:
            return
        done = f"job:cheap:{job.key}"
        if not ws <= now < we or self.state.events.kv_get(done) == str(round(ws)):
            return
        if now < start or self.running(job.key):
            return
        self.state.events.kv_set(done, str(round(ws)))
        self.start(job.key, "cheapest hour" if from_forecast else "window start")

    # -- the run itself ------------------------------------------------------ #
    def _log(self, run: Run, ok: bool, text: str) -> None:
        run.log.append({"ts": round(self.clock()), "ok": ok, "text": text[:300]})
        del run.log[:-LOG_LINES]

    def _wait(self, run: Run, seconds: float) -> None:
        end = self.clock() + seconds
        while self.clock() < end:
            if run.cancel.is_set():
                raise Cancelled()
            self.sleep(min(5.0, max(0.0, end - self.clock())))
        if run.cancel.is_set():
            raise Cancelled()

    def _run(self, job: Job, run: Run) -> None:
        state = self.state
        server = state.cfg.servers.get(job.server)
        try:
            for i, step in enumerate(job.steps):
                if run.cancel.is_set():
                    raise Cancelled()
                run.step, run.current = i + 1, step.describe()
                state._emit("job", job.server, job=job.key, status="running", step=run.step, current=run.current)
                try:
                    msg = self._step(job, server, step, run)
                    self._log(run, True, f"{step.describe()}: {msg}" if msg else step.describe())
                except StepFailed as err:
                    self._log(run, False, f"{step.describe()}: {err}")
                    if not step.optional:
                        raise
        except Cancelled:
            run.status, run.message = "cancelled", "cancelled"
            self._log(run, False, "cancelled")
        except StepFailed as err:
            run.status, run.message = "error", f"step {run.step}: {err}"
            if job.on_error == "sleep" and server and server.sleep:
                ok, why = state.sleep_server(job.server, source="job", reason=f"{job.name} failed")
                self._log(run, ok, "put back to sleep" if ok else f"sleep failed: {why}")
        except Exception as err:  # noqa: BLE001 - a broken job must not kill the thread silently
            LOG.exception("Job %s crashed", job.name)
            run.status, run.message = "error", f"step {run.step}: {err}"
        else:
            run.status, run.message = "ok", ""
        run.finished = self.clock()
        run.current = ""
        took = round(run.finished - run.started)
        state.events.kv_set(f"job:{job.key}", json.dumps(run.public()))
        state.events.record_job(job.server, job.key, run.status, f"{job.name}: {run.message or 'done'} ({took} s)")
        LOG.info("Job %s finished: %s%s", job.name, run.status, f" ({run.message})" if run.message else "")
        name = server.name if server else job.server
        if run.status == "error":
            state.notifier.notify("job_failed", job=job.name, server=name, error=run.message, job_key=job.key,
                                  server_key=job.server)
        elif run.status == "ok":
            state.notifier.notify("job_done", job=job.name, server=name, seconds=took, job_key=job.key,
                                  server_key=job.server)
        state._emit("job", job.server, job=job.key, status=run.status, message=run.message)
        if run.status == "ok":
            for nxt in job.then:
                ok, why = self.start(nxt, f"after {job.name}")
                if not ok:
                    LOG.info("Job %s: next job %s not started (%s)", job.name, nxt, why)

    def _step(self, job: Job, server: Any, step: Step, run: Run) -> str:
        state, a = self.state, step.args
        if step.type == "wake":
            services = state.cfg.services_of(job.server)
            state.note_activity(job.server)
            if not services:
                state.wakers[job.server].send_wake()
                return "packets sent"
            svc, waker = services[0], state.wakers[job.server]
            if waker.service_up(svc):
                return "already up"
            # Wake in the background and watch here, so "Cancel" works while the server boots.
            state.wake_service(svc, source="job", wait=False)
            start = self.clock()
            timeout = server.timeout + 15
            while self.clock() - start < timeout:
                self._wait(run, max(1.0, server.check_interval))
                if waker.service_up(svc):
                    return f"up after {self.clock() - start:.0f} s"
            raise StepFailed(f"not reachable after {timeout:.0f} s")
        if step.type == "sleep":
            ok, why = state.sleep_server(job.server, source="job", reason=job.name)
            if not ok:
                raise StepFailed(why)
            return ""
        if step.type == "command":
            cfg = power.SleepConfig("ssh", user=server.sleep.user, port=server.sleep.port, key=server.sleep.key,
                                    command=a["command"])
            try:
                res = subprocess.run(power.ssh_command(cfg, server.ip), capture_output=True, text=True, timeout=120)
            except (subprocess.TimeoutExpired, power.PowerError, OSError) as err:
                raise StepFailed(str(err) or err.__class__.__name__) from None
            out = (res.stdout.strip() or res.stderr.strip()).splitlines()
            if res.returncode != 0:
                raise StepFailed(f"exit {res.returncode}" + (f": {out[-1][:160]}" if out else ""))
            return out[-1][:160] if out else ""
        if step.type == "http":
            body = a["body"]
            data = json.dumps(body).encode() if isinstance(body, (dict, list)) else (
                body.encode() if isinstance(body, str) else None)
            headers = dict(a["headers"])
            if isinstance(body, (dict, list)):
                headers.setdefault("Content-Type", "application/json")
            req = urllib.request.Request(a["url"], data=data, method=a["method"], headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - user-configured URL
                    code = resp.status
            except urllib.error.HTTPError as err:
                code = err.code
            except (urllib.error.URLError, OSError) as err:
                raise StepFailed(str(getattr(err, "reason", err))) from None
            if (a["expect"] and code != a["expect"]) or (not a["expect"] and code >= 400):
                raise StepFailed(f"HTTP {code}")
            return f"HTTP {code}"
        if step.type == "sabnzbd":
            try:
                res = busy_mod.sab_api(a["url"], a["api_key"], a["action"])
            except Exception as err:  # noqa: BLE001
                raise StepFailed(str(getattr(err, "reason", err))) from None
            if isinstance(res, dict) and res.get("status") is False:
                raise StepFailed(str(res.get("error") or "SABnzbd said no"))
            return ""
        if step.type == "homeassistant":
            try:
                power.ha_service(state.cfg.homeassistant, a["service"], a["entity_id"], a["data"])
            except Exception as err:  # noqa: BLE001
                raise StepFailed(str(err) or err.__class__.__name__) from None
            return ""
        if step.type == "wait":
            self._wait(run, a["seconds"])
            return ""
        # wait_idle
        checks = a["checks"] or server.busy_checks
        deadline = self.clock() + a["timeout_minutes"] * 60
        idle, polls = 0, 0
        while True:
            if run.cancel.is_set():
                raise Cancelled()
            reason = next((r for r in (busy_mod.run_check(c, server, state.cfg.homeassistant) for c in checks)
                           if r), None)
            polls += 1
            if reason:
                idle = 0
                run.current = f"{step.describe()} – {reason}"
            else:
                idle += 1
                if idle >= a["idle_checks"]:
                    return f"idle after {polls} checks"
            if self.clock() >= deadline:
                raise StepFailed(f"still busy after {a['timeout_minutes']:g} min ({reason or 'idle'})")
            self._wait(run, a["interval_seconds"])

