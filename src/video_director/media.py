import json
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class MediaReport:
    duration_seconds: float
    width: int
    height: int
    frames_per_second: float
    video_codec: str
    has_audio: bool
    warnings: list[str]

    def to_json(self) -> bytes:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2).encode()


class MediaValidator:
    def normalize_vertical(self, payload: bytes, final_duration: int = 15) -> bytes:
        """Normalize a fully generated clip to the 1080x1920 delivery format."""
        with tempfile.TemporaryDirectory(prefix="video-director-") as directory:
            source = Path(directory) / "source.mp4"
            target = Path(directory) / "final.mp4"
            source.write_bytes(payload)

            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type",
                    "-of",
                    "json",
                    str(source),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            has_audio = any(
                stream.get("codec_type") == "audio"
                for stream in json.loads(probe.stdout).get("streams", [])
            )
            command = [
                "ffmpeg",
                "-y",
                "-i",
                str(source),
                "-vf",
                "scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,setsar=1,"
                f"tpad=stop_mode=clone:stop_duration={final_duration},fps=24,format=yuv420p",
            ]
            if has_audio:
                command.extend(["-af", "apad"])
            command.extend(
                [
                    "-t",
                    str(final_duration),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "medium",
                    "-crf",
                    "18",
                ]
            )
            if has_audio:
                command.extend(["-c:a", "aac", "-b:a", "192k"])
            command.extend(["-movflags", "+faststart", str(target)])
            subprocess.run(command, check=True, capture_output=True)
            return target.read_bytes()

    def probe(self, path: Path, expected_duration: int = 15) -> MediaReport:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate",
                "-of",
                "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        body = json.loads(result.stdout)
        video = next(stream for stream in body["streams"] if stream["codec_type"] == "video")
        audio = next(
            (stream for stream in body["streams"] if stream["codec_type"] == "audio"),
            None,
        )
        numerator, denominator = map(int, video["r_frame_rate"].split("/"))
        frames_per_second = numerator / denominator
        duration = float(body["format"]["duration"])
        warnings: list[str] = []
        if abs(duration - expected_duration) > 1:
            warnings.append("unexpected_duration")
        if video["width"] * 16 != video["height"] * 9:
            warnings.append("unexpected_aspect_ratio")
        if (int(video["width"]), int(video["height"])) != (1080, 1920):
            warnings.append("unexpected_resolution")
        if abs(frames_per_second - 24) > 0.01:
            warnings.append("unexpected_frame_rate")
        if video["codec_name"] != "h264":
            warnings.append("unexpected_video_codec")
        if audio is None:
            warnings.append("missing_audio")
        return MediaReport(
            duration_seconds=duration,
            width=int(video["width"]),
            height=int(video["height"]),
            frames_per_second=frames_per_second,
            video_codec=str(video["codec_name"]),
            has_audio=audio is not None,
            warnings=warnings,
        )
