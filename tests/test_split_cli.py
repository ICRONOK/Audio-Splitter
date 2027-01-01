"""
Tests del comando split sobre audio real (archivos WAV generados)
"""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from audio_splitter.core.enhanced_splitter import EnhancedAudioSplitter
from audio_splitter.core.splitter import AudioSplitter, parse_segment
from audio_splitter.ui.cli import main, main_cli

ROOT = Path(__file__).parent.parent
SR = 8000


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """No leer ni escribir las preferencias reales del usuario"""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def stereo_wav(tmp_path):
    """10 s en estéreo, con un tono distinto en cada canal"""
    t = np.arange(SR * 10) / SR
    audio = np.stack([0.5 * np.sin(2 * np.pi * 440 * t), 0.25 * np.sin(2 * np.pi * 880 * t)], axis=1)
    path = tmp_path / "in.wav"
    sf.write(path, audio, SR)
    return path


@pytest.mark.parametrize("spec, expected", [
    ("0:30-1:30:intro", (30000, 90000, "intro")),
    ("1:30:45-2:15:30:segment2", (5445000, 8130000, "segment2")),
    ("59:00-1:01:00:cruce", (3540000, 3660000, "cruce")),
    ("90.5-165.75:segment3", (90500, 165750, "segment3")),
    ("0-90:segundos", (0, 90000, "segundos")),
    ("0:00.5-0:03.25:dec", (500, 3250, "dec")),
    ("0:00-0:03", (0, 3000, "")),
    ("0:00-0:03:01-intro", (0, 3000, "01-intro")),
    ("0:00-0:03:parte: dos", (0, 3000, "parte: dos")),
])
def test_parse_segment(spec, expected):
    assert parse_segment(spec) == expected


@pytest.mark.parametrize("spec", [
    "", "intro", "0:30", "0:30:intro", "a-b:x",
    "1:30-0:30:invertido", "0:30-0:30:vacio",
    "0:00-0:03:../fuera", "0:00-0:03:a/b", "0:00-0:03:a\\b",
    "0:00-0:03:01",  # ¿fin 0:03:01 o nombre "01"?
])
def test_parse_segment_rejects(spec):
    with pytest.raises(ValueError):
        parse_segment(spec)


def test_split_preserves_stereo_and_content(stereo_wav, tmp_path):
    out = tmp_path / "out"
    assert main_cli(["split", str(stereo_wav), "-s", "0:00-0:03:a", "0:03-0:06.5:b", "-o", str(out)])

    source, _ = sf.read(stereo_wav)
    for name, start, end in [("a", 0, 3), ("b", 3, 6.5)]:
        audio, sr = sf.read(out / f"{name}.wav")
        assert sr == SR
        np.testing.assert_allclose(audio, source[int(start * SR):int(end * SR)], atol=1e-4)


@pytest.mark.parametrize("flags", [["--enhanced"], ["--show-metrics"], ["--quality-validation"]])
def test_enhanced_split_succeeds(stereo_wav, tmp_path, flags):
    out = tmp_path / "out"
    assert main_cli(["split", str(stereo_wav), "-s", "0:00-0:03:a", "0:03-0:06", "-o", str(out), *flags])
    for name in ("a", "segment_2"):
        info = sf.info(out / f"{name}.wav")
        assert info.channels == 2
        assert info.duration == pytest.approx(3, abs=0.01)


def test_mono_input_stays_mono(tmp_path):
    source = tmp_path / "mono.wav"
    sf.write(source, np.full(SR * 2, 0.1), SR)
    assert main_cli(["split", str(source), "-s", "0-1:m", "-o", str(tmp_path)])
    assert sf.info(tmp_path / "m.wav").channels == 1


@pytest.mark.parametrize("flags", [[], ["--enhanced"]])
def test_segment_past_the_end(stereo_wav, tmp_path, flags):
    out = tmp_path / "out"
    args = ["split", str(stereo_wav), "-o", str(out), *flags, "-s"]
    assert not main_cli(args + ["0:20-0:25:fuera"])
    assert not (out / "fuera.wav").exists()
    assert main_cli(args + ["0:08-0:15:final"])
    assert sf.info(out / "final.wav").duration == pytest.approx(2, abs=0.01)


def test_duplicate_names_are_rejected(stereo_wav, tmp_path):
    out = tmp_path / "out"
    assert not main_cli(["split", str(stereo_wav), "-s", "0-1:a", "1-2:A", "-o", str(out)])
    assert not out.exists()


def test_core_rejects_names_outside_output_dir(stereo_wav, tmp_path):
    segments = [(0, 1000, "../fuera")]
    assert not AudioSplitter().split_audio(stereo_wav, segments, tmp_path / "out")
    assert not EnhancedAudioSplitter().split_audio_enhanced(stereo_wav, segments, tmp_path / "out")["success"]
    assert not (tmp_path / "fuera.wav").exists()


def test_console_entry_point_exit_codes(stereo_wav, tmp_path, monkeypatch):
    for spec, code in [("0-1:a", 0), ("malo", 1)]:
        monkeypatch.setattr(sys, "argv", ["audio-splitter", "split", str(stereo_wav), "-s", spec, "-o", str(tmp_path)])
        with pytest.raises(SystemExit) as exit_info:
            main()
        assert exit_info.value.code == code


def test_main_py_runs_cli_commands(stereo_wav, tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "split", str(stereo_wav), "-s", "0:00-0:01:a", "-o", str(tmp_path)],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "a.wav").exists()
