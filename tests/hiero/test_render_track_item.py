"""`ayon_hiero.api.rendering.render_track_item` in a real Hiero session.

The default shot uses clip frames 20-69 (media 1021-1070) on timeline
frames 0-49. Outputs start at frame 1001 at the cut in, so with 10 frames
of handles the files are 0991-1060 and hold media frames 1011-1080.
"""

import os
import re
import subprocess

import pytest

from ayon_hiero.api import rendering

SUBMISSIONS = [
    "Single Render Process",
    pytest.param("Frame Server", marks=pytest.mark.frameserver),
]
EXR_PROPERTIES = {"datatype": "16 bit half", "compression": "Zip (1 scanline)"}
FRAME_RE = re.compile(r"\.(\d+)\.\w+$")


def _render(item, tmp_path, **kwargs):
    options = {
        "name": "plate",
        "file_type": "exr",
        "codec_properties": EXR_PROPERTIES,
        "frame_start": 1001,
        "handle_start": 10,
        "handle_end": 10,
    }
    options.update(kwargs)
    return rendering.render_track_item(
        item, str(tmp_path / "render"), **options
    )


def _frame(path):
    return int(FRAME_RE.search(path).group(1))


def _use_submission(request, submission):
    if submission == "Frame Server":
        request.getfixturevalue("frame_server")


@pytest.mark.parametrize("submission", SUBMISSIONS)
def test_returns_when_all_files_exist(
    request, make_shot, tmp_path, submission
):
    _use_submission(request, submission)
    result = _render(make_shot(), tmp_path, submission=submission)

    assert len(result.files) == 70
    assert all(os.path.isfile(path) for path in result.files)


def test_frames_with_handles(make_shot, tmp_path, source_frame):
    result = _render(make_shot(), tmp_path)

    frames = [_frame(path) for path in result.files]
    assert frames == list(range(991, 1061))
    assert (result.frame_start, result.frame_end) == (991, 1060)
    assert (result.handle_start, result.handle_end) == (10, 10)
    by_frame = dict(zip(frames, result.files))
    assert source_frame(by_frame[991]) == 1011
    assert source_frame(by_frame[1001]) == 1021
    assert source_frame(by_frame[1050]) == 1070
    assert source_frame(by_frame[1060]) == 1080


def test_frames_without_handles(make_shot, tmp_path, source_frame):
    result = _render(make_shot(), tmp_path, handle_start=0, handle_end=0)

    assert [_frame(path) for path in result.files] == list(range(1001, 1051))
    assert source_frame(result.files[0]) == 1021
    assert source_frame(result.files[-1]) == 1070


def test_different_head_and_tail_handles(make_shot, tmp_path, source_frame):
    result = _render(make_shot(), tmp_path, handle_start=5, handle_end=10)

    assert [_frame(path) for path in result.files] == list(range(996, 1061))
    assert (result.handle_start, result.handle_end) == (5, 10)
    assert source_frame(result.files[0]) == 1016
    assert source_frame(result.files[-1]) == 1080


def test_handles_clamped_to_available_media(make_shot, tmp_path, source_frame):
    # 3 frames of media before the cut in, 4 after the cut out
    result = _render(make_shot(source_in=3, source_out=95), tmp_path)

    assert (result.handle_start, result.handle_end) == (3, 4)
    frames = [_frame(path) for path in result.files]
    assert frames == list(range(998, 1001 + 93 + 4))
    assert source_frame(result.files[0]) == 1001
    assert source_frame(result.files[-1]) == 1100


@pytest.mark.parametrize("submission", SUBMISSIONS)
def test_movie_output(request, make_shot, tmp_path, ffprobe, submission):
    _use_submission(request, submission)
    result = _render(
        make_shot(),
        tmp_path,
        file_type="mov",
        codec_properties={},
        submission=submission,
    )

    assert not result.is_sequence
    assert len(result.files) == 1
    assert result.files[0].endswith(".mov")
    output = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "csv=p=0",
            result.files[0],
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert int(output.strip()) == 70


def test_linear_exr_keeps_pixel_values(
    project, make_shot, tmp_path, pixel_average, frame_coded_sequence
):
    result = _render(make_shot(), tmp_path)

    assert result.colorspace == project.lutSettingFloat()
    source = frame_coded_sequence.replace(".1001.", ".1021.")
    by_frame = {_frame(path): path for path in result.files}
    assert pixel_average(by_frame[1001]) == pytest.approx(
        pixel_average(source), abs=1e-4
    )


def test_output_colorspace_is_applied(make_shot, tmp_path, pixel_average):
    result = _render(make_shot(), tmp_path, colorspace="sRGB")

    assert result.colorspace == "sRGB"
    # linear 0.25 and 0.5 encoded with the sRGB curve
    _, green, blue = pixel_average(result.files[0])
    assert green == pytest.approx(0.537, abs=0.01)
    assert blue == pytest.approx(0.735, abs=0.01)


def test_offline_media_raises(make_shot, tmp_path):
    item = make_shot(media=str(tmp_path / "missing" / "plate.1001.exr"))

    with pytest.raises(rendering.RenderError, match="offline"):
        _render(item, tmp_path)


def _add_grade(item):
    effect = item.parentTrack().createEffect("Grade", trackItem=item)
    effect.node()["white"].setValue(2.0)
    return effect


def test_effects_not_baked_by_default(make_shot, tmp_path, pixel_average):
    item = make_shot()
    _add_grade(item)

    result = _render(item, tmp_path)

    assert pixel_average(result.files[0])[1] == pytest.approx(0.25, abs=1e-3)


def test_effects_baked_with_include_effects(
    make_shot, tmp_path, pixel_average
):
    item = make_shot()
    _add_grade(item)

    result = _render(item, tmp_path, include_effects=True)

    assert pixel_average(result.files[0])[1] == pytest.approx(0.5, abs=1e-3)


def test_output_folder_holds_only_rendered_files(make_shot, tmp_path):
    result = _render(make_shot(), tmp_path)

    on_disk = sorted(
        os.path.join(root, name)
        for root, _, names in os.walk(str(tmp_path / "render"))
        for name in names
    )
    assert on_disk == sorted(result.files)


def test_retimed_shot_renders_source_range(make_shot, tmp_path, source_frame):
    # Retimes are not baked: the source range of the item is rendered and
    # handles count source frames. At 2x Hiero keeps the timeline range
    # 0-39 and stretches the source range to 20-98.
    item = make_shot(source_in=20, source_out=59, speed=2.0)
    assert (int(item.sourceIn()), int(item.sourceOut())) == (20, 98)

    result = _render(item, tmp_path)

    # 10 frames of media before the cut in, 1 after the cut out
    assert (result.handle_start, result.handle_end) == (10, 1)
    frames = [_frame(path) for path in result.files]
    assert frames == list(range(991, 1001 + 78 + 1 + 1))
    assert source_frame(result.files[0]) == 1011
    assert source_frame(result.files[-1]) == 1100


def test_track_item_tags_unchanged(make_shot, tmp_path):
    item = make_shot()
    tags_before = sorted(tag.name() for tag in item.tags())

    _render(item, tmp_path)

    assert sorted(tag.name() for tag in item.tags()) == tags_before


def test_source_range_overrides_item_range(make_shot, tmp_path, source_frame):
    # One more source frame after the item's cut out (media 1071)
    result = _render(
        make_shot(),
        tmp_path,
        handle_start=0,
        handle_end=0,
        source_range=(20, 70),
    )

    assert [_frame(path) for path in result.files] == list(range(1001, 1052))
    assert source_frame(result.files[0]) == 1021
    assert source_frame(result.files[-1]) == 1071


@pytest.mark.parametrize("source_range", [(-1, 49), (20, 100), (86420, 86469)])
def test_source_range_outside_media_raises(make_shot, tmp_path, source_range):
    # A range outside the clip renders black frames, e.g. a range off by
    # the media's timecode start renders ~86400 of them
    with pytest.raises(rendering.RenderError, match="outside"):
        _render(make_shot(), tmp_path, source_range=source_range)

    assert not (tmp_path / "render").exists()


def test_movie_source_frames(
    make_shot, tmp_path, frame_coded_movie, movie_frame
):
    item = make_shot(media=frame_coded_movie)

    # Written in the movie's colourspace, so the gray levels round-trip
    result = _render(
        item, tmp_path, colorspace=item.sourceMediaColourTransform()
    )

    assert [_frame(path) for path in result.files] == list(range(991, 1061))
    assert movie_frame(result.files[0]) == 10
    assert movie_frame(result.files[-1]) == 79


def test_retimed_shot_movie_output_uses_item_range(
    make_shot, tmp_path, ffprobe
):
    # Item source 20-98 at 2x: 10 media frames before the cut, 1 after
    item = make_shot(source_in=20, source_out=59, speed=2.0)

    result = _render(item, tmp_path, file_type="mov", codec_properties={})

    assert (result.handle_start, result.handle_end) == (1, 1)
    output = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "csv=p=0",
            result.files[0],
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert int(output.strip()) == 79 + 2


class RecordingProgress:
    """`RenderProgress` that records the reports, cancels when told."""

    def __init__(self, cancel_after=None):
        self.values = []
        self.frame_counts = set()
        self.cancel_after = cancel_after

    def set_progress(self, progress, frame_count):
        self.values.append(progress)
        self.frame_counts.add(frame_count)

    def is_cancelled(self):
        if self.cancel_after is None:
            return False
        return bool(self.values) and self.values[-1] > self.cancel_after


@pytest.mark.parametrize("submission", SUBMISSIONS)
def test_progress_reported_while_rendering(
    request, make_shot, tmp_path, source_frame, submission
):
    _use_submission(request, submission)
    progress = RecordingProgress()

    result = _render(
        make_shot(), tmp_path, submission=submission, progress=progress
    )

    frames = [_frame(path) for path in result.files]
    assert frames == list(range(991, 1061))
    assert source_frame(result.files[0]) == 1011
    assert source_frame(result.files[-1]) == 1080
    assert progress.values == sorted(progress.values)
    assert progress.values[-1] == 1.0
    assert progress.frame_counts == {70}


@pytest.mark.parametrize("submission", SUBMISSIONS)
@pytest.mark.parametrize(
    "cancel_after", [None, 0.0], ids=["at-once", "rendering"]
)
def test_progress_cancel_stops_render(
    request, make_shot, tmp_path, submission, cancel_after
):
    _use_submission(request, submission)
    if cancel_after is None:
        progress = RecordingProgress()
        progress.is_cancelled = lambda: True
    else:
        progress = RecordingProgress(cancel_after=cancel_after)

    with pytest.raises(rendering.RenderCancelled):
        _render(
            make_shot(source_in=0, source_out=99),
            tmp_path,
            handle_start=0,
            handle_end=0,
            submission=submission,
            progress=progress,
        )

    # How long Hiero's queue takes to start and stop the task depends on the
    # machine (up to `CANCEL_TIMEOUT`, then the render is given up), so no
    # time limit here. Nothing is left rendering: the next render works.
    result = _render(make_shot(), tmp_path / "next", submission=submission)
    assert len(result.files) == 70


@pytest.mark.parametrize("with_progress", [False, True])
def test_unreachable_frame_server_raises(
    make_shot, tmp_path, monkeypatch, with_progress
):
    from hiero.ui.nuke_bridge import FnNsFrameServer

    monkeypatch.setattr(
        FnNsFrameServer, "isServerRunning", lambda timeout=1: False
    )

    with pytest.raises(rendering.RenderError, match="Frame Server"):
        _render(
            make_shot(),
            tmp_path,
            submission="Frame Server",
            progress=RecordingProgress() if with_progress else None,
        )


@pytest.mark.parametrize("submission", SUBMISSIONS)
@pytest.mark.parametrize(
    "media, source_in",
    [
        pytest.param("sequence_from_1", 0, id="sequence-cut-at-start"),
        pytest.param("sequence_from_1", 5, id="sequence-5-frames-in"),
        pytest.param("frame_coded_movie", 0, id="movie-cut-at-start"),
    ],
)
def test_head_handle_below_file_frame_zero(
    request, make_shot, tmp_path, pixel_average, submission, media, source_in
):
    # Hiero pads a missing head handle with black frames only down to
    # file frame 0, then starts at file frame 0 and still numbers that
    # file with the requested start frame. Movies are numbered from 1.
    # Review 5927505591 of ynput/ayon-hiero#185.
    _use_submission(request, submission)
    item = make_shot(
        media=request.getfixturevalue(media),
        source_in=source_in,
        source_out=source_in + 16,
    )
    assert int(item.source().sourceIn()) < 11

    if media == "frame_coded_movie":
        # gray level is 2 * frame index, from 0
        decode = request.getfixturevalue("movie_frame")
    else:
        # red is frame / 1000, file frame 1 is clip frame 0

        def decode(path):
            return int(round(pixel_average(path)[0] * 1000)) - 1

    # Written in the media's colourspace, so the pixel values round-trip
    result = _render(
        item,
        tmp_path,
        handle_start=11,
        handle_end=11,
        submission=submission,
        colorspace=item.sourceMediaColourTransform(),
    )

    head = min(11, source_in)
    assert (result.handle_start, result.handle_end) == (head, 11)
    assert [_frame(path) for path in result.files] == list(
        range(1001 - head, 1001 + 16 + 11 + 1)
    )
    assert decode(result.files[0]) == source_in - head
    by_frame = {_frame(path): path for path in result.files}
    assert decode(by_frame[1001]) == source_in
    assert decode(result.files[-1]) == source_in + 16 + 11
