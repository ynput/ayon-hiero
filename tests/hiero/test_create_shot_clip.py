"""The shot instance made by "Create Publishable Clip", in a real Hiero.

The publisher shows the creator attributes of the `shotMain` instance, so
`frameEnd` must be the last frame of the clip, not the one after it: a clip
of 50 frames that starts at 1001 ends at 1050.

`CreateShotClip` is the real class, working on real track items. Only what
needs an AYON session is replaced: the create context (the instance
creators just keep the data they are given) and the timeline selection.
"""

import types

import ayon_api
import hiero.core
import pytest

from ayon_hiero.api import constants, lib
from ayon_hiero.plugins.create.create_shot_clip import (
    CreateShotClip,
    EditorialAudioInstanceCreator,
    EditorialPlateInstanceCreator,
    HieroShotInstanceCreator,
)

WORKFILE_FRAME_START = 1001
CLIP_DURATION = 50

PRESETS = {
    "plate_product_types": ["plate"],
    "hierarchy": "{folder}/{sequence}",
    "clipRename": False,
    "clipName": "{track}{sequence}{shot}",
    "countFrom": 10,
    "countSteps": 10,
    "folder": "shots",
    "episode": "ep01",
    "sequence": "{_sequence_}",
    "track": "{_track_}",
    "shot": "sh###",
    "vSyncOn": False,
    "workfileFrameStart": WORKFILE_FRAME_START,
    "handleStart": 10,
    "handleEnd": 10,
}


class _StubInstanceCreator:
    """Instance creator that keeps the data of the instances it creates."""

    def __init__(self, identifier):
        self.identifier = identifier
        self.created = []

    def create(self, instance_data, track_item=None, server_tasks=None):
        instance = _StubInstance(instance_data)
        instance.transient_data["track_item"] = track_item
        self.created.append(instance)
        return instance


class _StubInstance(dict):
    """Instance whose data are the data it was created with."""

    def __init__(self, instance_data):
        super().__init__(instance_data)
        self.setdefault("instance_id", f"id-{id(self)}")
        self.transient_data = {}

    def data_to_store(self):
        return dict(self)


@pytest.fixture
def creator(monkeypatch, make_shot):
    """`CreateShotClip` on a timeline with one 50 frame clip, and the shot
    creator whose instances tell what the creator made."""
    item = make_shot(source_in=20, source_out=19 + CLIP_DURATION)
    assert item.duration() == CLIP_DURATION

    monkeypatch.setattr(lib, "get_current_project", lambda: item.project())
    monkeypatch.setattr(
        lib, "get_current_sequence", lambda *args, **kwargs: item.parentSequence()
    )
    monkeypatch.setattr(lib, "get_track_items", lambda *args, **kwargs: [item])
    # No shot on the server
    monkeypatch.setattr(
        ayon_api,
        "get_tasks_by_folder_paths",
        lambda project_name, folder_paths, **kwargs: {
            path: [] for path in folder_paths
        },
    )

    instance_creators = {
        creator_class.identifier: _StubInstanceCreator(creator_class.identifier)
        for creator_class in (
            HieroShotInstanceCreator,
            EditorialPlateInstanceCreator,
            EditorialAudioInstanceCreator,
        )
    }
    clip_creator = object.__new__(CreateShotClip)
    clip_creator.presets = PRESETS
    clip_creator.create_context = types.SimpleNamespace(
        creators=instance_creators, instances=[], project_name="ayon_tests"
    )
    clip_creator._add_instance_to_context = lambda instance: None
    clip_creator.item = item
    clip_creator.shot_creator = instance_creators[
        HieroShotInstanceCreator.identifier
    ]
    return clip_creator


def _pre_create_data(creator, **overrides):
    """What the publisher passes: the default of every creator option."""
    data = {}
    for attr_def in creator.get_pre_create_attr_defs():
        if isinstance(attr_def.key, str):
            data[attr_def.key] = attr_def.default
    data.update(overrides)
    return data


def _creator_attributes(shot_creator):
    assert len(shot_creator.created) == 1
    return shot_creator.created[0]["creator_attributes"]


def _assert_frame_range(attributes, workfile_frame_start=WORKFILE_FRAME_START):
    assert attributes["frameStart"] == workfile_frame_start
    assert attributes["frameEnd"] == workfile_frame_start + CLIP_DURATION - 1
    # The range in the publisher and the length of the clip agree.
    assert (
        attributes["frameEnd"] - attributes["frameStart"] + 1
        == attributes["clipDuration"]
    )
    assert attributes["clipOut"] - attributes["clipIn"] + 1 == CLIP_DURATION


def test_new_shot_frame_end_is_last_frame(creator):
    creator.create(
        "editorialMain",
        {"folderPath": "/shots"},
        _pre_create_data(creator),
    )

    attributes = _creator_attributes(creator.shot_creator)
    assert (attributes["frameStart"], attributes["frameEnd"]) == (1001, 1050)
    _assert_frame_range(attributes)


@pytest.mark.parametrize("workfile_frame_start", [1, 1001, 86400])
def test_new_shot_frame_end_for_workfile_start(
    creator, workfile_frame_start
):
    creator.create(
        "editorialMain",
        {"folderPath": "/shots"},
        _pre_create_data(
            creator,
            workfileFrameStart=workfile_frame_start,
            handleStart=0,
            handleEnd=0,
        ),
    )

    _assert_frame_range(
        _creator_attributes(creator.shot_creator), workfile_frame_start
    )


def test_legacy_tag_shot_frame_end_is_last_frame(creator):
    """A clip with an OpenPype tag is converted to a new shot instance."""
    tag = hiero.core.Tag(constants.LEGACY_OPENPYPE_TAG_NAME)
    metadata = tag.metadata()
    for key, value in {
        "tag.hierarchy": "shots/sq01",
        "tag.folderPath": "/shots/sq01/sh010",
        "tag.workfileFrameStart": str(WORKFILE_FRAME_START),
        "tag.handleStart": "10",
        "tag.handleEnd": "10",
        "tag.variant": "main",
        "tag.productName": "plateMain",
        "tag.audio": "False",
        "tag.hierarchyData": "{}",
    }.items():
        metadata.setValue(key, value)
    creator.item.addTag(tag)

    creator._collect_legacy_instance(creator.item)

    attributes = _creator_attributes(creator.shot_creator)
    assert (attributes["frameStart"], attributes["frameEnd"]) == (1001, 1050)
    _assert_frame_range(attributes)
