"""Handles of `CollectShot` in a real Hiero session.

The test media has frames 1001-1100, so a shot on clip frames 3-95 has 3
frames of media before its cut in and 4 after its cut out.
"""

import importlib.util
import logging
import os

import pyblish.api
import pytest

PLUGIN_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "client",
    "ayon_hiero",
    "plugins",
    "publish",
    "collect_shots.py",
)


@pytest.fixture(scope="module")
def collect_shot():
    spec = importlib.util.spec_from_file_location("collect_shots", PLUGIN_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CollectShot


@pytest.fixture
def warnings(collect_shot):
    records = []
    handler = logging.Handler(logging.WARNING)
    handler.emit = records.append
    collect_shot.log.addHandler(handler)
    yield records
    collect_shot.log.removeHandler(handler)


def _inject(collect_shot, track_item, handle_start=10, handle_end=10):
    instance = pyblish.api.Context().create_instance("shotMain")
    instance.data.update({
        "families": [],
        "instance_id": "id",
        "clip_index": track_item.guid(),
        "trackItem": track_item,
        "creator_attributes": {
            "handleStart": handle_start,
            "handleEnd": handle_end,
        },
    })
    collect_shot._inject_editorial_shared_data(instance)
    return instance


def test_handles_reduced_to_available_media_warn(
    make_shot, collect_shot, warnings
):
    instance = _inject(collect_shot, make_shot(source_in=3, source_out=95))

    assert (instance.data["handleStart"], instance.data["handleEnd"]) == (3, 4)
    messages = [record.getMessage() for record in warnings]
    assert messages == [
        "Head handle of 'shotMain' reduced from 10 to 3 frames,"
        " not enough media before the clip.",
        "Tail handle of 'shotMain' reduced from 10 to 4 frames,"
        " not enough media after the clip.",
    ]


def test_handles_within_available_media_do_not_warn(
    make_shot, collect_shot, warnings
):
    instance = _inject(collect_shot, make_shot(), handle_start=5)

    assert (instance.data["handleStart"], instance.data["handleEnd"]) == (5, 10)
    assert warnings == []
