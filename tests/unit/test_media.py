from pathlib import Path

from video_director.media import MediaValidator


def test_existing_seedance_sample_is_valid() -> None:
    report = MediaValidator().probe(Path("曼谷一杯到底-seedance2-15s.mp4"), 15)
    assert report.width == 1080
    assert report.height == 1920
    assert report.frames_per_second == 24
    assert report.has_audio is True
    assert report.warnings == []
