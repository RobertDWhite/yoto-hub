"""Uploads episodes to Yoto for podcasts in "yoto" mode.

Uploaded episodes are ordinary Make Your Own audio: they play from Yoto, not
from this server. Files pass through a temporary directory, one at a time, and
nothing is kept here afterwards.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
import time
from typing import Any

import httpx

from . import db, media, yoto

# Yoto's limits for Make Your Own cards.
MAX_TRACK_SECONDS = 60 * 60
MAX_TRACK_BYTES = 100_000_000
TRANSCODE_TIMEOUT = 900


class TooLong(Exception):
    """Over Yoto's per-track limit; the episode keeps streaming from this server."""


async def upload_file(path: str, sha: str, filename: str, mime: str = "audio/mpeg") -> dict[str, Any]:
    """Upload one audio file and wait for Yoto to convert it."""
    res = await yoto.request("GET", "/media/transcode/audio/uploadUrl",
                             params={"sha256": sha, "filename": filename})
    up = res.get("upload", res)
    if up.get("uploadUrl"):  # absent when Yoto already has this exact file
        async def body():
            with open(path, "rb") as f:
                while chunk := f.read(256 * 1024):
                    yield chunk

        async with httpx.AsyncClient(timeout=600) as c:
            r = await c.put(up["uploadUrl"], content=body(),
                            headers={"Content-Type": mime, "Content-Length": str(os.path.getsize(path))})
            r.raise_for_status()
    deadline = time.time() + TRANSCODE_TIMEOUT
    while time.time() < deadline:
        t = await yoto.request("GET", f"/media/upload/{up['uploadId']}/transcoded", params={"loudnorm": "false"})
        tr = t.get("transcode") or (t.get("data") or {}).get("transcode") or {}
        if tr.get("transcodedSha256"):
            return {"sha": tr["transcodedSha256"], **(tr.get("transcodedInfo") or {})}
        await asyncio.sleep(3)
    raise TimeoutError("Yoto did not finish converting the file")


async def _fetch(ep: dict[str, Any], path: str) -> str:
    """Download an episode to `path`, returning its SHA-256."""
    sha, size = hashlib.sha256(), 0
    async with media.http().stream("GET", ep["enclosure_url"]) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            async for chunk in r.aiter_bytes(256 * 1024):
                size += len(chunk)
                if size > MAX_TRACK_BYTES:
                    raise TooLong(f"over {MAX_TRACK_BYTES // 1_000_000} MB")
                sha.update(chunk)
                f.write(chunk)
    if size < 10_000:
        raise ValueError(f"download too small ({size} bytes)")
    return sha.hexdigest()


async def upload_episode(ep: dict[str, Any]) -> None:
    try:
        if ep["duration"] > MAX_TRACK_SECONDS:
            raise TooLong("over 60 minutes")
        with tempfile.TemporaryDirectory(prefix="yoto-hub-") as tmp:
            path = os.path.join(tmp, "audio")
            sha = await _fetch(ep, path)
            info = await upload_file(path, sha, f"{ep['token']}.{media.ext_for(ep)}", ep["enclosure_type"])
        db.execute(
            "UPDATE episodes SET yoto_state = 'done', yoto_error = '', yoto_sha = ?, yoto_format = ?, "
            "yoto_duration = ?, yoto_size = ? WHERE id = ?",
            (info["sha"], info.get("format") or "aac", int(info.get("duration") or ep["duration"] or 0),
             int(info.get("fileSize") or 0), ep["id"]),
        )
    except TooLong as e:
        db.execute("UPDATE episodes SET yoto_state = 'toolong', yoto_error = ? WHERE id = ?", (str(e), ep["id"]))
    except yoto.NotConnected:
        raise
    except Exception as e:  # noqa: BLE001 - recorded, and retried after the next feed check
        db.execute("UPDATE episodes SET yoto_state = 'error', yoto_error = ? WHERE id = ?",
                   ((str(e) or repr(e))[:500], ep["id"]))
        raise


PENDING = (
    "SELECT e.* FROM episodes e JOIN podcasts p ON p.id = e.podcast_id "
    "WHERE p.mode = 'yoto' AND p.enabled = 1 AND e.hidden = 0 AND e.yoto_state = 'none' "
    "ORDER BY e.podcast_id, e.pub_date, e.id LIMIT 1"
)


class UploadWorker:
    """Uploads pending episodes one at a time, then updates the podcast's cards."""

    PUSH_EVERY = 10  # finished cards appear along the way, not only at the end

    def __init__(self) -> None:
        self.wake = asyncio.Event()
        self.current = ""

    async def _push(self, podcast_id: int) -> None:
        from . import sync

        try:
            await sync.push_podcast(podcast_id)
        except Exception as e:  # noqa: BLE001 - the next scheduled sync tries again
            db.log("error", f"updating cards after upload failed: {str(e) or repr(e)}")

    async def run(self) -> None:
        active, since_push = 0, 0
        while True:
            ep = db.row(PENDING) if yoto.token_info()["connected"] else None
            if active and (ep is None or ep["podcast_id"] != active):
                await self._push(active)
                active, since_push = 0, 0
                continue
            if ep is None:
                self.current = ""
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=600)
                except asyncio.TimeoutError:
                    pass
                continue
            active, self.current = ep["podcast_id"], ep["title"]
            try:
                await upload_episode(ep)
            except yoto.NotConnected:
                await asyncio.sleep(60)
                continue
            except Exception as e:  # noqa: BLE001
                db.log("warn", f"upload to Yoto failed: {ep['title']}: {str(e) or repr(e)}")
                await asyncio.sleep(5)
            since_push += 1
            if since_push >= self.PUSH_EVERY:
                await self._push(active)
                since_push = 0


worker = UploadWorker()
