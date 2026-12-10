"""Read the active Antigravity subscription through the official quota command."""

import json
import subprocess
import time

from .common import UsageError, number, reset_timestamp, window
from .runtime import external_command_env


def parse_limits(data):
    try:
        if data["status"] != "SUCCESS" or data["command"]["name"] != "usage":
            raise ValueError
        groups = data["command"]["data"]["groups"]
        if not isinstance(groups, list):
            raise ValueError
        windows, notes = [], []
        for group in groups:
            name, buckets = group["name"], group["buckets"]
            if not isinstance(name, str) or not name.strip() or not isinstance(buckets, list):
                raise ValueError
            for bucket in buckets:
                period = bucket.get("window") or bucket["name"]
                if not isinstance(period, str) or not period.strip():
                    raise ValueError
                label = f"{name} ({period.removesuffix(' Remaining')})"
                reset = bucket.get("reset_time")
                # Some CLI versions use the Unix epoch for a window that hasn't started.
                resets_at = reset_timestamp(reset, "Antigravity") or None
                fraction = bucket.get("remaining_fraction")
                if fraction is not None:
                    if not number(fraction) or fraction > 1:
                        raise ValueError
                    windows.append(window(label, (1 - fraction) * 100, resets_at))
                else:
                    amount = bucket.get("remaining_amount")
                    if not number(amount):
                        raise ValueError
                    note = f"{label}: {amount} remaining"
                    if resets_at is not None:
                        note += f" (resets {reset})"
                    notes.append(note)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise UsageError("Antigravity returned invalid quota data") from None
    if not windows and not notes:
        raise UsageError("Antigravity returned no quota data for this account")
    return {"windows": windows, "notes": notes}


def fetch(profile, timeout=20, cancel=None):
    if cancel is not None and cancel.is_set():
        return {"error": "usage check cancelled"}
    try:
        result = subprocess.run(
            ["agy", "usage", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=True, timeout=timeout, env=external_command_env(),
        )
        return dict(parse_limits(json.loads(result.stdout)), fetched_at=time.time())
    except FileNotFoundError:
        return {"error": "install Antigravity CLI 1.5.22 or later and put agy on PATH"}
    except subprocess.TimeoutExpired:
        return {"error": "Antigravity usage check timed out"}
    except (OSError, subprocess.CalledProcessError):
        return {"error": "agy usage failed; check your Google login with agy usage and use CLI 1.5.22 or later"}
    except ValueError:
        return {"error": "Antigravity CLI returned invalid JSON"}
    except UsageError as exc:
        return {"error": str(exc)}
