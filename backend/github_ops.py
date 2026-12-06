"""GitHub integration stubs for IRIS backend."""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


# The token lives in the OS keyring so a backend restart does not silently
# disconnect GitHub. It is loaded into memory at import and never written to a
# repo file or log.
_KEYRING_SERVICE = "IRIS_GitHub"
_KEYRING_ACCOUNT = "pat"


def _load_saved_token() -> str | None:
    try:
        import keyring

        return keyring.get_password(_KEYRING_SERVICE, _KEYRING_ACCOUNT)
    except Exception:
        return None


_github_token: str | None = _load_saved_token()
_github_user: dict | None = None


def connect_with_pat(token: str) -> dict:
    """Store a GitHub Personal Access Token."""
    global _github_token, _github_user
    _github_token = token
    try:
        import keyring

        keyring.set_password(_KEYRING_SERVICE, _KEYRING_ACCOUNT, token)
    except Exception as exc:
        logger.warning("[github] could not save token to the OS keyring: %r", exc)
    # Try to fetch user info via GitHub API if requests is available
    try:
        import requests
        resp = requests.get(
            "https://api.github.com/user",
            headers={"Authorization": f"token {token}"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            _github_user = {
                "login": data.get("login"),
                "avatar_url": data.get("avatar_url"),
            }
            return {"status": "ok", **_github_user}
        # A fine-grained PAT scoped to one private repo commonly lacks
        # "Metadata: read", so /user answers 403. Log the real reason instead
        # of pretending the token connected.
        logger.warning(
            "[github] /user rejected the token: %s %s",
            resp.status_code,
            resp.text[:200],
        )
    except Exception as exc:
        logger.warning("[github] /user call failed: %r", exc)
    # The token is stored (git can still push with it), but GitHub would not
    # say whose it is. Report that plainly instead of a placeholder login.
    _github_user = {"login": None, "avatar_url": "", "limited": True}
    return {"status": "ok", **_github_user}


def is_connected() -> bool:
    """Return whether a GitHub PAT is stored."""
    return _github_token is not None


def get_token() -> Optional[str]:
    """Return the stored token for local git operations. Never log it."""
    return _github_token


def git_env() -> dict:
    """Environment for git commands that need credentials.

    The token goes in the environment, never in argv or .git/config, so it is
    not visible in process lists or left on disk. Used for clone, fetch and
    push of the selected private repo.
    """
    env = dict(os.environ)
    token = _github_token
    if token:
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Bearer {token}"
    return env


def check_repo_access(full_name: str) -> tuple[bool, str]:
    """Validate that the stored token can read this repo.

    A fine-grained token is often scoped to one repo while the repo list shows
    many. Checking first gives the user a plain message instead of a git error.
    """
    if not _github_token:
        return False, "Connect GitHub with a token first."
    try:
        import requests

        resp = requests.get(
            f"https://api.github.com/repos/{full_name}",
            headers={"Authorization": f"token {_github_token}"},
            timeout=15,
        )
        if resp.status_code == 200:
            return True, ""
        if resp.status_code == 404:
            return False, "That token cannot see this repository. Check its repository access in GitHub."
        if resp.status_code == 403:
            return False, "That token is not allowed to read this repository. Check its permissions in GitHub."
        return False, f"GitHub answered {resp.status_code}. Try reconnecting."
    except Exception as exc:
        logger.warning("[github] repo access check failed: %r", exc)
        return False, "Could not reach GitHub. Check your internet connection."


def disconnect() -> dict:
    """Remove stored GitHub credentials."""
    global _github_token, _github_user
    _github_token = None
    _github_user = None
    try:
        import keyring

        keyring.delete_password(_KEYRING_SERVICE, _KEYRING_ACCOUNT)
    except Exception:
        pass
    return {"status": "ok"}


def get_user() -> dict:
    """Return cached GitHub user info."""
    return _github_user or {}


def get_repos() -> list[dict]:
    """Return list of repositories for the authenticated user."""
    if not _github_token:
        return []
    try:
        import requests
        resp = requests.get(
            "https://api.github.com/user/repos?sort=updated&per_page=30",
            headers={"Authorization": f"token {_github_token}"},
            timeout=10,
        )
        if resp.status_code == 200:
            repos = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "full_name": r["full_name"],
                    "description": r.get("description", ""),
                    "updated_at": r["updated_at"],
                    "visibility": r.get("visibility") or ("private" if r.get("private") else "public"),
                    "default_branch": r.get("default_branch", ""),
                    "html_url": r.get("html_url", ""),
                }
                for r in resp.json()
            ]
            logger.info("[github] /user/repos returned %d repo(s)", len(repos))
            return repos
        logger.warning(
            "[github] /user/repos rejected the token: %s %s",
            resp.status_code,
            resp.text[:200],
        )
    except Exception as exc:
        logger.warning("[github] /user/repos call failed: %r", exc)
    return []


def generate_ssh_key(name: str, key_type: str = "ed25519") -> dict:
    """Generate a new SSH key pair using ssh-keygen."""
    import subprocess
    import tempfile
    import os

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            key_path = os.path.join(tmpdir, name)
            type_flag = "-t" + key_type
            result = subprocess.run(
                ["ssh-keygen", type_flag, "-f", key_path, "-N", "", "-C", f"{name}@iris"],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0 and os.path.exists(key_path + ".pub"):
                pass  # ssh-keygen may warn but still create keys
            if not os.path.exists(key_path + ".pub"):
                return {"status": "error", "error": "ssh-keygen failed"}
            with open(key_path + ".pub", "r", encoding="utf-8") as f:
                public_key = f.read().strip()
            # The private key is never read or returned: it leaves with the
            # temporary folder. Only the public half is useful to a caller.
            return {
                "status": "ok",
                "public_key": public_key,
            }
    except FileNotFoundError:
        return {"status": "error", "error": "ssh-keygen not found"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def list_ssh_keys() -> list[dict]:
    """Return SSH keys for the authenticated user (alias)."""
    return get_ssh_keys()


def delete_ssh_key(key_id: int) -> dict:
    """Delete an SSH key from the authenticated user's account."""
    if not _github_token:
        return {"status": "error", "error": "not connected"}
    try:
        import requests
        resp = requests.delete(
            f"https://api.github.com/user/keys/{key_id}",
            headers={"Authorization": f"token {_github_token}"},
            timeout=10,
        )
        if resp.status_code in (204, 200):
            return {"status": "ok"}
        return {"status": "error", "error": resp.text}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def get_ssh_keys() -> list[dict]:
    """Return SSH keys for the authenticated user."""
    if not _github_token:
        return []
    try:
        import requests
        resp = requests.get(
            "https://api.github.com/user/keys",
            headers={"Authorization": f"token {_github_token}"},
            timeout=10,
        )
        if resp.status_code == 200:
            return [
                {"id": k["id"], "title": k.get("title", ""), "key": k.get("key", "")}
                for k in resp.json()
            ]
    except Exception:
        pass
    return []


def add_ssh_key(title: str, key: str) -> dict:
    """Add an SSH key to the authenticated user's account."""
    if not _github_token:
        return {"status": "error", "error": "not connected"}
    try:
        import requests
        resp = requests.post(
            "https://api.github.com/user/keys",
            headers={"Authorization": f"token {_github_token}"},
            json={"title": title, "key": key},
            timeout=10,
        )
        if resp.status_code in (201, 200):
            return {"status": "ok", "id": resp.json().get("id")}
        return {"status": "error", "error": resp.text}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def get_gists() -> list[dict]:
    """Return gists for the authenticated user."""
    if not _github_token:
        return []
    try:
        import requests
        resp = requests.get(
            "https://api.github.com/gists?per_page=20",
            headers={"Authorization": f"token {_github_token}"},
            timeout=10,
        )
        if resp.status_code == 200:
            return [
                {
                    "id": g["id"],
                    "description": g.get("description", ""),
                    "html_url": g["html_url"],
                }
                for g in resp.json()
            ]
    except Exception:
        pass
    return []


def create_gist(description: str, files: dict, public: bool = False) -> dict:
    """Create a new gist."""
    if not _github_token:
        return {"status": "error", "error": "not connected"}
    try:
        import requests
        resp = requests.post(
            "https://api.github.com/gists",
            headers={"Authorization": f"token {_github_token}"},
            json={"description": description, "public": public, "files": files},
            timeout=10,
        )
        if resp.status_code == 201:
            data = resp.json()
            return {"status": "ok", "id": data["id"], "url": data["html_url"]}
        return {"status": "error", "error": resp.text}
    except Exception as e:
        return {"status": "error", "error": str(e)}
