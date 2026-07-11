from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime

from ytsummariser.adapters.sqlite_db import _now_iso
from ytsummariser.domain.entities import Summary, SummaryBullet, Transcript, TranscriptSource, Video
from ytsummariser.domain.summary_query import (
    SummaryListQuery,
    build_filter_clauses,
    build_order_clause,
)

_LIST_SELECT = """
    s.video_id, v.title, v.channel_name, v.channel_id, v.url, v.published_at,
    s.heading, s.summary, s.tldr, s.bullets_json, s.created_at
"""


class SqliteSummaryRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    async def save(self, video: Video, transcript: Transcript, summary: Summary) -> None:
        await asyncio.to_thread(self._save_sync, video, transcript, summary)

    async def save_video(self, video: Video) -> None:
        await asyncio.to_thread(self._save_video_sync, video)

    async def save_transcript(self, video: Video, transcript: Transcript) -> None:
        await asyncio.to_thread(self._save_transcript_sync, video, transcript)

    async def save_summary(self, video: Video, transcript: Transcript, summary: Summary) -> None:
        await asyncio.to_thread(self._save_summary_sync, video, transcript, summary)

    def _save_sync(self, video: Video, transcript: Transcript, summary: Summary) -> None:
        self._save_video_sync(video)
        self._save_transcript_sync(video, transcript)
        self._save_summary_sync(video, transcript, summary)

    def _save_video_sync(self, video: Video) -> None:
        pub = video.published_at.isoformat() + "Z" if video.published_at else None
        self._conn.execute(
            """
            INSERT INTO videos (video_id, title, channel_id, channel_name, url, published_at, duration_sec)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(video_id) DO UPDATE SET
                title = excluded.title,
                channel_id = excluded.channel_id,
                channel_name = excluded.channel_name,
                url = excluded.url,
                published_at = COALESCE(excluded.published_at, videos.published_at),
                duration_sec = excluded.duration_sec
            """,
            (
                video.video_id,
                video.title,
                video.channel_id,
                video.channel_name,
                video.url,
                pub,
                video.duration_sec,
            ),
        )
        self._conn.commit()

    def _save_transcript_sync(self, video: Video, transcript: Transcript) -> None:
        self._save_video_sync(video)
        now = _now_iso()
        char_count = len(transcript.text)
        existing = self._conn.execute(
            "SELECT fetched_at FROM transcripts WHERE video_id = ?",
            (video.video_id,),
        ).fetchone()
        fetched_at = existing["fetched_at"] if existing and existing["fetched_at"] else now
        self._conn.execute(
            """
            INSERT INTO transcripts (
                video_id, text, source, language, char_count, fetched_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(video_id) DO UPDATE SET
                text = excluded.text,
                source = excluded.source,
                language = excluded.language,
                char_count = excluded.char_count,
                updated_at = excluded.updated_at
            """,
            (
                video.video_id,
                transcript.text,
                transcript.source,
                transcript.language,
                char_count,
                fetched_at,
                now,
            ),
        )
        self._conn.commit()

    def _save_summary_sync(self, video: Video, transcript: Transcript, summary: Summary) -> None:
        bullets_json = json.dumps(
            [{"text": b.text, "timestamp_sec": b.timestamp_sec} for b in summary.bullets]
        )
        created = summary.created_at.replace(microsecond=0).isoformat() + "Z"
        fts_preview = f"{summary.heading}\n{summary.summary}"
        self._conn.execute(
            """
            INSERT INTO summaries (
                video_id, heading, summary, tldr, bullets_json, model_id, full_text, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(video_id) DO UPDATE SET
                heading = excluded.heading,
                summary = excluded.summary,
                tldr = excluded.tldr,
                bullets_json = excluded.bullets_json,
                model_id = excluded.model_id,
                full_text = excluded.full_text,
                created_at = excluded.created_at
            """,
            (
                video.video_id,
                summary.heading,
                summary.summary,
                summary.heading,
                bullets_json,
                summary.model_id,
                summary.full_text,
                created,
            ),
        )
        self._conn.execute("DELETE FROM summaries_fts WHERE video_id = ?", (video.video_id,))
        self._conn.execute(
            """
            INSERT INTO summaries_fts (video_id, title, channel_name, tldr, full_text, transcript)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                video.video_id,
                video.title,
                video.channel_name,
                fts_preview,
                summary.full_text,
                transcript.text,
            ),
        )
        self._conn.commit()

    async def get_by_video_id(self, video_id: str) -> Summary | None:
        return await asyncio.to_thread(self._get_sync, video_id)

    def _get_sync(self, video_id: str) -> Summary | None:
        row = self._conn.execute(
            """
            SELECT video_id, heading, summary, tldr, bullets_json, model_id, created_at
            FROM summaries WHERE video_id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            return None
        heading, summary_text = _heading_and_summary(row)
        bullets_raw = json.loads(row["bullets_json"])
        return Summary(
            video_id=row["video_id"],
            heading=heading,
            summary=summary_text,
            bullets=tuple(
                SummaryBullet(text=b.text, timestamp_sec=int(b["timestamp_sec"])) for b in bullets_raw
            ),
            model_id=row["model_id"],
            created_at=datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).replace(tzinfo=None),
        )

    async def exists(self, video_id: str) -> bool:
        return await asyncio.to_thread(self._exists_sync, video_id)

    def _exists_sync(self, video_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM summaries WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        return row is not None

    async def has_transcript(self, video_id: str) -> bool:
        return await asyncio.to_thread(self._has_transcript_sync, video_id)

    def _has_transcript_sync(self, video_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM transcripts WHERE video_id = ? AND text != ''",
            (video_id,),
        ).fetchone()
        return row is not None

    async def list_recent(self, limit: int = 50) -> list[dict]:
        return await self.list_filtered(SummaryListQuery(limit=limit))

    async def list_filtered(self, query: SummaryListQuery) -> list[dict]:
        return await asyncio.to_thread(self._list_filtered_sync, query)

    async def list_videos_missing_published_at(self, limit: int = 100) -> list[tuple[str, str]]:
        return await asyncio.to_thread(self._list_videos_missing_published_at_sync, limit)

    async def count_videos_missing_published_at(self) -> int:
        return await asyncio.to_thread(self._count_videos_missing_published_at_sync)

    async def patch_published_at(self, video_id: str, published_at: datetime) -> None:
        await asyncio.to_thread(self._patch_published_at_sync, video_id, published_at)

    def _list_filtered_sync(self, query: SummaryListQuery) -> list[dict]:
        where_sql, params = build_filter_clauses(query)
        order_sql = build_order_clause(query)
        rows = self._conn.execute(
            f"""
            SELECT {_LIST_SELECT.strip()}
            FROM summaries s
            JOIN videos v ON v.video_id = s.video_id
            WHERE 1=1{where_sql}
            {order_sql}
            LIMIT ?
            OFFSET ?
            """,
            (*params, query.limit, query.offset),
        ).fetchall()
        return [_summary_row_to_dict(r) for r in rows]

    def _list_videos_missing_published_at_sync(self, limit: int) -> list[tuple[str, str]]:
        rows = self._conn.execute(
            """
            SELECT video_id, url
            FROM videos
            WHERE published_at IS NULL AND url IS NOT NULL AND url != ''
            ORDER BY video_id
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [(row["video_id"], row["url"]) for row in rows]

    def _count_videos_missing_published_at_sync(self) -> int:
        row = self._conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM videos
            WHERE published_at IS NULL AND url IS NOT NULL AND url != ''
            """
        ).fetchone()
        return int(row["n"])

    def _patch_published_at_sync(self, video_id: str, published_at: datetime) -> None:
        iso = published_at.replace(microsecond=0).isoformat() + "Z"
        self._conn.execute(
            "UPDATE videos SET published_at = ? WHERE video_id = ?",
            (iso, video_id),
        )
        self._conn.commit()

    async def count_since(self, since: datetime) -> int:
        return await asyncio.to_thread(self._count_since_sync, since)

    def _count_since_sync(self, since: datetime) -> int:
        iso = since.replace(microsecond=0).isoformat() + "Z"
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM summaries WHERE created_at > ?",
            (iso,),
        ).fetchone()
        return int(row["n"])

    async def list_titles_since(self, since: datetime, limit: int = 5) -> list[str]:
        return await asyncio.to_thread(self._list_titles_since_sync, since, limit)

    def _list_titles_since_sync(self, since: datetime, limit: int) -> list[str]:
        iso = since.replace(microsecond=0).isoformat() + "Z"
        rows = self._conn.execute(
            """
            SELECT v.title
            FROM summaries s
            JOIN videos v ON v.video_id = s.video_id
            WHERE s.created_at > ?
            ORDER BY s.created_at DESC
            LIMIT ?
            """,
            (iso, limit),
        ).fetchall()
        return [row["title"] for row in rows]

    async def search(self, query: str, limit: int = 50) -> list[dict]:
        return await self.search_filtered(query, SummaryListQuery(limit=limit))

    async def search_filtered(self, text: str, query: SummaryListQuery) -> list[dict]:
        return await asyncio.to_thread(self._search_filtered_sync, text, query)

    def _search_filtered_sync(self, text: str, query: SummaryListQuery) -> list[dict]:
        where_sql, params = build_filter_clauses(query)
        order_sql = build_order_clause(query)
        rows = self._conn.execute(
            f"""
            SELECT {_LIST_SELECT.strip()}
            FROM summaries_fts f
            JOIN summaries s ON s.video_id = f.video_id
            JOIN videos v ON v.video_id = s.video_id
            WHERE summaries_fts MATCH ?{where_sql}
            {order_sql}
            LIMIT ?
            OFFSET ?
            """,
            (text, *params, query.limit, query.offset),
        ).fetchall()
        return [_summary_row_to_dict(r) for r in rows]

    async def get_detail(self, video_id: str) -> dict | None:
        return await asyncio.to_thread(self._get_detail_sync, video_id)

    async def get_transcript(self, video_id: str) -> Transcript | None:
        return await asyncio.to_thread(self._get_transcript_sync, video_id)

    async def get_transcript_detail(self, video_id: str) -> dict | None:
        return await asyncio.to_thread(self._get_transcript_detail_sync, video_id)

    async def get_video(self, video_id: str) -> Video | None:
        return await asyncio.to_thread(self._get_video_sync, video_id)

    def _get_transcript_sync(self, video_id: str) -> Transcript | None:
        row = self._conn.execute(
            "SELECT video_id, text, source, language FROM transcripts WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        if not row:
            return None
        return Transcript(
            video_id=row["video_id"],
            text=row["text"],
            source=TranscriptSource(row["source"]),
            language=row["language"],
        )

    def _get_transcript_detail_sync(self, video_id: str) -> dict | None:
        row = self._conn.execute(
            """
            SELECT video_id, text, source, language, char_count, fetched_at, updated_at
            FROM transcripts WHERE video_id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "video_id": row["video_id"],
            "text": row["text"],
            "source": row["source"],
            "language": row["language"],
            "char_count": row["char_count"],
            "fetched_at": row["fetched_at"],
            "updated_at": row["updated_at"],
        }

    async def get_video(self, video_id: str) -> Video | None:
        return await asyncio.to_thread(self._get_video_sync, video_id)

    async def delete(self, video_id: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, video_id)

    async def prune_orphan_fts(self) -> int:
        return await asyncio.to_thread(self._prune_orphan_fts_sync)

    def _prune_orphan_fts_sync(self) -> int:
        cur = self._conn.execute(
            """
            DELETE FROM summaries_fts
            WHERE video_id NOT IN (SELECT video_id FROM summaries)
            """
        )
        self._conn.commit()
        return cur.rowcount

    def _delete_sync(self, video_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM summaries WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        if not row:
            return False
        self._conn.execute("DELETE FROM summaries_fts WHERE video_id = ?", (video_id,))
        self._conn.execute("DELETE FROM summaries WHERE video_id = ?", (video_id,))
        self._conn.execute("DELETE FROM transcripts WHERE video_id = ?", (video_id,))
        self._conn.execute("DELETE FROM jobs WHERE video_id = ?", (video_id,))
        self._conn.execute("DELETE FROM videos WHERE video_id = ?", (video_id,))
        self._conn.commit()
        return True

    def _get_video_sync(self, video_id: str) -> Video | None:
        row = self._conn.execute(
            """
            SELECT video_id, title, channel_id, channel_name, url, published_at, duration_sec
            FROM videos WHERE video_id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            return None
        pub = None
        if row["published_at"]:
            pub = datetime.fromisoformat(row["published_at"].replace("Z", "+00:00")).replace(tzinfo=None)
        return Video(
            video_id=row["video_id"],
            title=row["title"],
            channel_id=row["channel_id"],
            channel_name=row["channel_name"],
            url=row["url"],
            published_at=pub,
            duration_sec=row["duration_sec"],
        )

    def _get_detail_sync(self, video_id: str) -> dict | None:
        row = self._conn.execute(
            """
            SELECT s.video_id, v.title, v.channel_name, v.channel_id, v.url, v.published_at,
                   s.heading, s.summary, s.tldr, s.bullets_json,
                   s.model_id, s.created_at, t.source AS transcript_source,
                   t.char_count AS transcript_char_count
            FROM summaries s
            JOIN videos v ON v.video_id = s.video_id
            LEFT JOIN transcripts t ON t.video_id = s.video_id
            WHERE s.video_id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            return None
        return _summary_row_to_dict(row, include_model=True)


def _heading_and_summary(row: sqlite3.Row) -> tuple[str, str]:
    heading = row["heading"] if row["heading"] else row["tldr"]
    summary_text = row["summary"] if row["summary"] else row["tldr"]
    return heading, summary_text


def _summary_row_to_dict(row: sqlite3.Row, *, include_model: bool = False) -> dict:
    bullets_raw = json.loads(row["bullets_json"])
    heading, summary_text = _heading_and_summary(row)
    out = {
        "video_id": row["video_id"],
        "title": row["title"],
        "channel_name": row["channel_name"],
        "url": row["url"],
        "heading": heading,
        "summary": summary_text,
        "bullets": bullets_raw,
        "created_at": row["created_at"],
    }
    if "channel_id" in row.keys():
        out["channel_id"] = row["channel_id"]
    if "published_at" in row.keys() and row["published_at"]:
        out["published_at"] = row["published_at"]
    if include_model:
        out["model_id"] = row["model_id"]
        out["transcript_source"] = row["transcript_source"]
        if row["transcript_char_count"] is not None:
            out["transcript_char_count"] = row["transcript_char_count"]
    return out
