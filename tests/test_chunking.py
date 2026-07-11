from ytsummariser.domain.chunking import chunk_transcript


def test_chunk_transcript_splits_text():
    text = "word " * 500
    chunks = chunk_transcript("vid1", text, chunk_size=200, overlap=20, duration_sec=600)
    assert len(chunks) > 1
    assert chunks[0].video_id == "vid1"
    assert chunks[0].chunk_index == 0
    assert chunks[0].timestamp_sec == 0


def test_chunk_transcript_estimates_timestamp():
    text = "a" * 1000
    chunks = chunk_transcript("vid1", text, chunk_size=500, overlap=0, duration_sec=100)
    assert chunks[0].timestamp_sec == 0
    assert chunks[1].timestamp_sec == 50


def test_chunk_transcript_empty():
    assert chunk_transcript("vid1", "   ") == []
