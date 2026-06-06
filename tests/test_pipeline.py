from pathlib import Path

import pytest

from app.pipeline import (
    MediaInfo,
    PipelineArtifacts,
    build_audio_to_video_command,
    format_srt_timestamp,
    validate_input_media,
    wrap_caption,
)


def test_format_srt_timestamp():
    assert format_srt_timestamp(3723.456) == "01:02:03,456"


def test_wrap_caption_limits_lines():
    text = "Este e um texto longo o suficiente para precisar de quebra em duas linhas"
    wrapped = wrap_caption(text, max_chars=24, max_lines=2)
    assert len(wrapped.splitlines()) <= 2
    assert "Este e um texto longo" in wrapped


def test_validate_input_media_accepts_audio_only():
    media = MediaInfo(metadata={}, has_audio=True, has_video=False, duration=10.0)
    validate_input_media(media)


def test_validate_input_media_rejects_missing_audio():
    media = MediaInfo(metadata={}, has_audio=False, has_video=True, duration=10.0)
    with pytest.raises(ValueError, match="não possui stream de áudio"):
        validate_input_media(media)


def test_build_audio_to_video_command_creates_original_video(tmp_path: Path):
    artifacts = PipelineArtifacts(
        workdir=tmp_path,
        original_video=tmp_path / "video_original.mp4",
        transcript_txt=tmp_path / "transcricao.txt",
        transcript_timestamped_txt=tmp_path / "transcricao_tempo.txt",
        subtitle_srt=tmp_path / "legenda.srt",
        output_video=tmp_path / "saida.mp4",
    )

    command = build_audio_to_video_command("ffmpeg", tmp_path / "entrada.mp3", artifacts, duration=12.345)

    assert "color=c=black:s=1920x1080:r=30" in command
    assert command[command.index("-map") + 1] == "0:v:0"
    assert "1:a:0" in command
    assert "12.345" in command
    assert str(artifacts.original_video) in command
