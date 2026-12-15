"""`CollectFrameTagInstances` publish plugin in a real Hiero session."""

import pyblish.api
from conftest import load_publish_plugin

from ayon_hiero.api import tags

FRAME = 10


def test_frame_from_tag_position(make_shot):
    sequence = make_shot().parentSequence()
    frame_main = tags.tag_data()["FrameMain"]
    tag = tags.create_tag("FrameMain", frame_main)
    sequence.addTagToRange(tag, FRAME, FRAME)

    context = pyblish.api.Context()
    context.data.update(
        {
            "activeTimeline": sequence,
            "folderEntity": {"path": "/shots/sh010"},
        }
    )
    plugin = load_publish_plugin(
        "collect_frame_tag_instances.py", "CollectFrameTagInstances"
    )
    plugin().process(context)

    (instance,) = context
    assert instance.data["productName"] == "frameMain"
    assert instance.data["frames"] == [FRAME]
