from __future__ import annotations

import logging
from datetime import datetime

from ytsummariser.domain.entities import Channel, JobStatus, Video
from ytsummariser.domain.ports import ChannelMonitor, ChannelRepository, JobRepository, SummaryRepository
from ytsummariser.domain.youtube import is_youtube_short

logger = logging.getLogger(__name__)


class PollChannels:
    def __init__(
        self,
        channels: ChannelRepository,
        jobs: JobRepository,
        summaries: SummaryRepository,
        monitor: ChannelMonitor,
    ) -> None:
        self._channels = channels
        self._jobs = jobs
        self._summaries = summaries
        self._monitor = monitor

    async def fetch_recent_videos(self, channel: Channel, *, limit: int = 15) -> list[Video]:
        videos = await self._monitor.list_new_videos(channel, since=None)
        return videos[:limit]

    async def poll_all(self, *, reconcile: bool = False) -> int:
        channels = await self._channels.list_subscribed()
        if not channels:
            return 0

        now = datetime.utcnow()
        enqueued = 0
        for channel in channels:
            try:
                enqueued += await self._poll_channel(channel, now=now, reconcile=reconcile)
            except Exception:
                logger.exception("Channel poll failed for %s", channel.channel_id)
        return enqueued

    async def poll_one(self, channel_id: str, *, reconcile: bool = False) -> int | None:
        channel = await self._channels.get(channel_id)
        if channel is None:
            return None
        return await self._poll_channel(channel, now=datetime.utcnow(), reconcile=reconcile)

    async def _poll_channel(self, channel: Channel, *, now: datetime, reconcile: bool) -> int:
        if reconcile:
            since = channel.subscribed_at
        else:
            since = channel.last_polled_at or channel.subscribed_at

        videos = await self._monitor.list_new_videos(channel, since=since)
        enqueued = 0
        for video in videos:
            if not self._should_enqueue(video, channel):
                continue
            if await self._summaries.exists(video.video_id):
                continue
            job = await self._jobs.get(video.video_id)
            if job and job.status in (JobStatus.PENDING, JobStatus.RUNNING, JobStatus.COMPLETED):
                continue
            await self._jobs.enqueue(video.video_id, video.url)
            enqueued += 1
            logger.info("Enqueued channel video %s from %s", video.video_id, channel.name)

        await self._channels.update_last_polled(channel.channel_id, now)
        return enqueued

    @staticmethod
    def _should_enqueue(video: Video, channel: Channel) -> bool:
        if is_youtube_short(url=video.url, duration_sec=video.duration_sec):
            return False
        if video.published_at is None:
            return False
        return video.published_at > channel.subscribed_at
