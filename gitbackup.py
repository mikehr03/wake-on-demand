"""Every saved config as a commit in a Git repository (GitHub, Gitea or Forgejo).

    config_backup:
      repo: https://github.com/you/wake-config        # or https://git.example.com/you/wake-config
      token: "..."                                    # may write to that repository (contents)
      branch: main
      path: config.yaml
      secrets: false                                  # true: commit tokens and passwords too

Uses the repository's "contents" API, so no git is needed in the container.
Without ``secrets: true`` tokens, passwords and API keys are committed as ********.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


class BackupError(ValueError):
    pass


@dataclass(frozen=True)
class BackupConfig:
    repo: str
    token: str
    branch: str = "main"
    path: str = "config.yaml"
    secrets: bool = False

    @property
    def owner_repo(self) -> tuple[str, str, str]:
        u = urllib.parse.urlsplit(self.repo)
        parts = [p for p in u.path.split("/") if p]
        name = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
        return u.netloc.lower(), parts[0], name

    @property
    def is_github(self) -> bool:
        return self.owner_repo[0] in ("github.com", "www.github.com")

    def contents_url(self) -> str:
        host, owner, name = self.owner_repo
        path = urllib.parse.quote(self.path.strip("/"))
        scheme = urllib.parse.urlsplit(self.repo).scheme
        if self.is_github:
            return f"https://api.github.com/repos/{owner}/{name}/contents/{path}"
        return f"{scheme}://{host}/api/v1/repos/{owner}/{name}/contents/{path}"

    @property
    def web_url(self) -> str:
        host, owner, name = self.owner_repo
        scheme = urllib.parse.urlsplit(self.repo).scheme
        return f"{scheme}://{host}/{owner}/{name}"


def parse_backup(raw: Any) -> BackupConfig | None:
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise BackupError("config_backup must be a mapping with repo and token")
    repo = str(raw.get("repo") or "").strip().rstrip("/")
    if not repo:
        return None
    u = urllib.parse.urlsplit(repo)
    if u.scheme not in ("http", "https") or len([p for p in u.path.split("/") if p]) != 2:
        raise BackupError("config_backup.repo must look like https://github.com/you/wake-config")
    token = str(raw.get("token") or "").strip()
    if not token:
        raise BackupError("config_backup.token is required (it may write to the repository)")
    path = str(raw.get("path") or "config.yaml").strip().strip("/")
    if not path or ".." in path.split("/"):
        raise BackupError("config_backup.path must be a file path like config.yaml")
    return BackupConfig(repo, token, str(raw.get("branch") or "main").strip(), path, bool(raw.get("secrets")))


def _call(cfg: BackupConfig, method: str, url: str, body: dict | None = None) -> tuple[int, Any]:
    auth = f"Bearer {cfg.token}" if cfg.is_github else f"token {cfg.token}"
    headers = {"Authorization": auth, "Accept": "application/json", "User-Agent": "wake-on-demand"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 - user-configured URL
            raw = resp.read()
            return resp.status, json.loads(raw or b"null")
    except urllib.error.HTTPError as err:
        try:
            detail = json.loads(err.read() or b"null")
        except ValueError:
            detail = None
        return err.code, detail


def push(cfg: BackupConfig, text: str, message: str) -> str:
    """Commit ``text``. Returns "unchanged" or the commit id; raises BackupError."""
    url = cfg.contents_url()
    ref = "?" + urllib.parse.urlencode({"ref": cfg.branch})
    try:
        code, current = _call(cfg, "GET", url + ref)
    except (urllib.error.URLError, OSError) as err:
        raise BackupError(f"{cfg.owner_repo[0]} not reachable: {getattr(err, 'reason', err)}") from None
    sha = None
    if code == 200 and isinstance(current, dict):
        sha = current.get("sha")
        try:
            if base64.b64decode(current.get("content") or "").decode("utf-8") == text:
                return "unchanged"
        except (ValueError, UnicodeDecodeError):
            pass
    elif code in (401, 403):
        raise BackupError(f"the token may not read the repository (HTTP {code})")
    elif code != 404:
        raise BackupError(f"repository answered HTTP {code}: {_message(current)}")
    body = {"message": message, "content": base64.b64encode(text.encode("utf-8")).decode(), "branch": cfg.branch}
    if sha:
        body["sha"] = sha
    method = "PUT" if (cfg.is_github or sha) else "POST"
    try:
        code, res = _call(cfg, method, url, body)
    except (urllib.error.URLError, OSError) as err:
        raise BackupError(f"{cfg.owner_repo[0]} not reachable: {getattr(err, 'reason', err)}") from None
    if code not in (200, 201):
        if code == 404:
            raise BackupError("repository or branch not found (or the token may not write to it)")
        raise BackupError(f"commit failed (HTTP {code}): {_message(res)}")
    commit = (res or {}).get("commit") or {}
    return str(commit.get("sha") or "ok")[:12]


def _message(res: Any) -> str:
    if isinstance(res, dict):
        return str(res.get("message") or "")[:200]
    return ""


def check(cfg: BackupConfig) -> tuple[str, str]:
    """For the self-check: can the token write to the repository? Returns (ok | warn | error, detail)."""
    host, owner, name = cfg.owner_repo
    scheme = urllib.parse.urlsplit(cfg.repo).scheme
    url = (f"https://api.github.com/repos/{owner}/{name}" if cfg.is_github
           else f"{scheme}://{host}/api/v1/repos/{owner}/{name}")
    try:
        code, res = _call(cfg, "GET", url)
    except (urllib.error.URLError, OSError) as err:
        return "error", f"{host} not reachable: {getattr(err, 'reason', err)}"
    if code in (401, 403):
        return "error", f"token rejected (HTTP {code})"
    if code == 404:
        return "error", f"{owner}/{name} not found (or the token may not see it)"
    if code != 200 or not isinstance(res, dict):
        return "error", f"HTTP {code}: {_message(res)}"
    perms = res.get("permissions") or {}
    where = f"{owner}/{name}, branch {cfg.branch}, {cfg.path}"
    if perms and not perms.get("push"):
        return "error", f"{where} – the token may read but not write"
    if not res.get("private") and cfg.secrets:
        return "warn", f"{where} – the repository is public but secrets: true commits tokens and passwords"
    return "ok", where + ("" if res.get("private") else " (public repository, secrets are masked)")
