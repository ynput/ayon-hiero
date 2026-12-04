"""`CollectFrameTagInstances` publish plugin in a real Hiero session.

The `frame` instances it makes must exist, with their folder and task,
before ayon-core's `CollectInstanceEntities` fills the entities of all
instances, so before `folderEntity` is collected on the context.
"""

import pyblish.api
from conftest import load_publish_plugin

from ayon_hiero.api import tags

FRAME = 10


def _collect_frames_plugin():
    return load_publish_plugin(
        "collect_frame_tag_instances.py", "CollectFrameTagInstances"
    )


def test_order_after_plates_before_instance_entities():
    collect_plate = load_publish_plugin("collect_plates.py", "CollectPlate")
    order = _collect_frames_plugin().order

    # 'CollectPlate' adds the 'clip' family the plugin is filtered by.
    assert collect_plate.order < order
    # ayon-core's 'CollectInstanceEntities'
    assert order < pyblish.api.CollectorOrder - 0.4


def test_frame_instance_without_folder_entity(make_shot):
    sequence = make_shot().parentSequence()
    frame_main = tags.tag_data()["FrameMain"]
    # 'start' too: the plugin reads it, not the tag's in time (#189).
    metadata = dict(frame_main["metadata"], start=FRAME)
    tag = tags.create_tag("FrameMain", dict(frame_main, metadata=metadata))
    sequence.addTagToRange(tag, FRAME, FRAME)

    context = pyblish.api.Context()
    context.data.update(
        {
            "activeTimeline": sequence,
            "folderPath": "/shots/sh010",
            "task": "edit",
        }
    )
    _collect_frames_plugin()().process(context)

    (instance,) = context
    assert instance.data["productName"] == "frameMain"
    assert instance.data["folderPath"] == "/shots/sh010"
    assert instance.data["task"] == "edit"
    assert instance.data["frames"] == [FRAME]
