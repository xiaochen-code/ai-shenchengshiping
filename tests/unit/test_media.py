from pathlib import Path

from video_director.media import MediaValidator

FIXTURE_VIDEO = Path(__file__).parents[1] / "fixtures" / "seedance-sample.mp4"


def test_packaged_media_fixture_is_valid() -> None:
    report = MediaValidator().probe(FIXTURE_VIDEO, 15)
    assert report.width == 1080
    assert report.height == 1920
    assert report.frames_per_second == 24
    assert report.has_audio is True
    assert report.warnings == []
