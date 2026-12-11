"""'Frame Reference' tags publish a frame of a shot as an image product.

The creators run on a real timeline with the stub create context of
'test_clip_task_assignment', without a server. A publisher refresh is
emulated: the instances are collected again, then auto-created.
"""

import functools
import subprocess

import pyblish.api
import pytest
import test_clip_task_assignment as task_tests
from conftest import load_publish_plugin
from test_clip_task_assignment import (
    COMP_AND_EDIT,
    PLATE_ID,
    SHOT_ID,
    _collect,
    _publish_context,
    add_task_tag,
    make_clip_creator,
    products,
    run_create,
)

from ayon_core.pipeline.create import ParentFlags
from ayon_hiero.api import tags

# Fixtures of the task assignment tests: the clip creator module and an
#   empty current sequence
create_module = task_tests.create_module
timeline = task_tests.timeline

FRAME_ID = "io.ayon.creators.hiero.frame_reference"
INSTANCE_KEY = "frame_reference_instance"
# No product name profiles: ayon-core's default template '{family}{Variant}'
FRAME_SETTINGS = {
    "core": {"tools": {"creator": {"product_name_profiles": []}}}
}


def add_frame_tag(sequence, frame, name=None, metadata=None):
    """Drop a 'Frame Reference' tag on a frame of the sequence."""
    data = dict(tags.tag_data()[tags.FRAME_REFERENCE_TAG_NAME])
    if metadata is not None:
        data["metadata"] = metadata
    tag = tags.create_tag(name or tags.FRAME_REFERENCE_TAG_NAME, data)
    sequence.addTagToRange(tag, frame, frame)
    return next(
        tag for tag in reversed(sequence.tags()) if tag.inTime() == frame
    )


def move_frame_tag(sequence, tag, frame):
    """Move a tag to another frame, with its metadata."""
    metadata = tags.get_tag_data(tag)
    sequence.removeTag(tag)
    return add_frame_tag(sequence, frame, metadata=metadata)


def create_shots(create_module, task_assignment=None):
    """'Create Publishable Clip' on all clips of the timeline."""
    clip_creator = make_clip_creator(create_module, task_assignment)
    run_create(clip_creator)
    return clip_creator.create_context


def make_frame_creator(context, settings=None):
    """The frame creator in a create context; its callbacks are kept in
    'context.callbacks' to be called like the create context does."""
    from ayon_hiero.plugins.create.create_frame_reference import (
        CreateFrameReference,
    )

    context.host_name = "hiero"
    context.get_current_project_entity = lambda: {
        "name": context.project_name,
        "taskTypes": [],
    }
    context.callbacks = {}
    context.add_instances_added_callback = functools.partial(
        context.callbacks.__setitem__, "instances_added"
    )
    context.add_value_changed_callback = functools.partial(
        context.callbacks.__setitem__, "value_changed"
    )
    creator = CreateFrameReference(settings or FRAME_SETTINGS, context)
    context.creators[creator.identifier] = creator
    return creator


def refresh(create_module, context=None):
    """Publisher refresh: collect all instances, then auto-create.

    With 'context' the shots of that context are used, else they are
    collected again from the timeline.
    """
    if context is None:
        clip_creator = make_clip_creator(create_module)
        clip_creator.collect_instances()
        context = clip_creator.create_context
    creator = make_frame_creator(context)
    creator.collect_instances()
    creator.create()
    return creator


def frames(creator):
    return products(creator.create_context.instances, FRAME_ID)


def shot_names(creator):
    """Product names of the frames by the clip name of their shot."""
    shots = {
        instance.id: instance.transient_data["track_item"].name()
        for instance in creator.create_context.instances
        if instance.creator_identifier == SHOT_ID
    }
    return sorted(
        (shots[frame.parent_instance_id], frame["productName"])
        for frame in frames(creator)
    )


# --- Creator ---


def test_tag_above_shot_makes_image_product(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    tag = add_frame_tag(timeline.sequence, 11)

    creator = refresh(create_module, context)

    (shot,) = products(context.instances, SHOT_ID)
    (frame,) = frames(creator)
    assert frame["productName"] == "imageFrame1012"
    assert frame["productType"] == "image"
    assert frame["folderPath"] == shot["folderPath"]
    assert frame.parent_instance_id == shot.id
    # Disabled and removed with its shot
    assert frame.parent_flags == (
        ParentFlags.share_active | ParentFlags.parent_lifetime
    )
    assert frame.has_promised_context
    # The tag keeps the instance for the next refresh
    assert tags.get_tag_data(tag)[INSTANCE_KEY]["instance_id"] == frame.id
    (frame,) = frames(refresh(create_module))
    assert frame["productName"] == "imageFrame1012"


def test_frames_of_shot_ranges(create_module, timeline):
    """The first frame of each clip is the first frame of its shot."""
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010", timeline_in=0, duration=50)
    timeline.add_clip(track, "sh020", timeline_in=50, duration=30)
    context = create_shots(create_module)
    for frame in (0, 49, 50, 79):
        add_frame_tag(timeline.sequence, frame)

    creator = refresh(create_module, context)

    assert shot_names(creator) == [
        ("sh010", "imageFrame1001"),
        ("sh010", "imageFrame1050"),
        ("sh020", "imageFrame1001"),
        ("sh020", "imageFrame1030"),
    ]


def test_topmost_shot_gets_the_frame(create_module, timeline):
    lower = timeline.add_track("V1")
    upper = timeline.add_track("V2")
    timeline.add_clip(lower, "sh010", timeline_in=0, duration=50)
    timeline.add_clip(upper, "sh020", timeline_in=10, duration=20)
    context = create_shots(create_module)
    add_frame_tag(timeline.sequence, 15)

    creator = refresh(create_module, context)

    assert shot_names(creator) == [("sh020", "imageFrame1006")]


def test_tag_outside_shots_makes_nothing(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010", duration=50)
    context = create_shots(create_module)
    tag = add_frame_tag(timeline.sequence, 70)

    creator = refresh(create_module, context)

    assert frames(creator) == []
    assert INSTANCE_KEY not in tags.get_tag_data(tag)


def test_tag_moved_to_another_shot(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010", timeline_in=0, duration=50)
    timeline.add_clip(track, "sh020", timeline_in=50, duration=50)
    context = create_shots(create_module)
    tag = add_frame_tag(timeline.sequence, 5)
    (frame,) = frames(refresh(create_module, context))

    move_frame_tag(timeline.sequence, tag, 60)
    creator = refresh(create_module)

    (moved,) = frames(creator)
    assert moved.id == frame.id
    assert shot_names(creator) == [("sh020", "imageFrame1011")]


def test_variant_changed_by_user_is_kept(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    tag = add_frame_tag(timeline.sequence, 5)
    creator = refresh(create_module, context)
    (frame,) = frames(creator)
    frame["variant"] = "matte"
    frame["productName"] = "imageMatte"
    creator.update_instances([(frame, None)])

    move_frame_tag(timeline.sequence, tag, 7)
    (frame,) = frames(refresh(create_module))

    assert frame["variant"] == "matte"
    assert frame["productName"] == "imageMatte"
    assert frame["shotFrame"] == 1008


def test_copied_tag_gets_own_instance(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    tag = add_frame_tag(timeline.sequence, 5)
    refresh(create_module, context)

    add_frame_tag(timeline.sequence, 20, metadata=tags.get_tag_data(tag))
    creator = refresh(create_module)

    names = [frame["productName"] for frame in frames(creator)]
    assert sorted(names) == ["imageFrame1006", "imageFrame1021"]
    assert len({frame.id for frame in frames(creator)}) == 2


def test_copy_outside_shots_keeps_instance(create_module, timeline):
    """The copy of a tag over a gap doesn't take the original's product."""
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010", timeline_in=10)
    context = create_shots(create_module)
    tag = add_frame_tag(timeline.sequence, 20)
    (frame,) = frames(refresh(create_module, context))

    add_frame_tag(timeline.sequence, 2, metadata=tags.get_tag_data(tag))
    creator = refresh(create_module)

    (copied,) = frames(creator)
    assert copied.id == frame.id
    assert shot_names(creator) == [("sh010", "imageFrame1011")]


def test_frames_of_shots_created_later(create_module, timeline):
    """Shots made in the publisher get their frames without a refresh."""
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    add_frame_tag(timeline.sequence, 5)
    clip_creator = make_clip_creator(create_module)
    context = clip_creator.create_context
    creator = refresh(create_module, context)
    assert frames(creator) == []

    run_create(clip_creator)
    context.callbacks["instances_added"](
        {"instances": products(context.instances, SHOT_ID)}
    )

    assert shot_names(creator) == [("sh010", "imageFrame1006")]


def test_frame_follows_shot_start_frame(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    add_frame_tag(timeline.sequence, 5)
    creator = refresh(create_module, context)

    (shot,) = products(context.instances, SHOT_ID)
    shot["creator_attributes"]["workfileFrameStart"] = 2001
    context.callbacks["value_changed"](
        {
            "changes": [
                {
                    "instance": shot,
                    "changes": {
                        "creator_attributes": {"workfileFrameStart": 2001}
                    },
                }
            ]
        }
    )

    assert shot_names(creator) == [("sh010", "imageFrame2006")]


def test_product_name_template_with_task(create_module, timeline):
    """A template that needs the task falls back to the default one."""
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    add_frame_tag(timeline.sequence, 5)
    profile = {
        "product_base_types": [],
        "product_types": [],
        "host_names": [],
        "task_names": [],
        "task_types": [],
        "template": "{product[type]}{Task}{Variant}",
    }
    settings = {
        "core": {"tools": {"creator": {"product_name_profiles": [profile]}}}
    }
    creator = make_frame_creator(context, settings)
    creator.collect_instances()
    creator.create()

    assert shot_names(creator) == [("sh010", "imageFrame1006")]


def test_removed_instance_removes_tag(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    add_frame_tag(timeline.sequence, 5)
    creator = refresh(create_module, context)

    creator.remove_instances(frames(creator))

    assert frames(creator) == []
    assert not [
        tag
        for tag in timeline.sequence.tags()
        if tags.is_frame_reference_tag(tag)
    ]


def test_frame_main_tag_of_older_workfile(create_module, timeline):
    track = timeline.add_track("V1")
    timeline.add_clip(track, "sh010")
    context = create_shots(create_module)
    add_frame_tag(
        timeline.sequence,
        5,
        name="FrameMain",
        metadata={
            "productType": "frame",
            "productName": "main",
            "format": "png",
        },
    )

    creator = refresh(create_module, context)

    assert shot_names(creator) == [("sh010", "imageFrame1006")]


def test_project_frame_main_tag_is_renamed(timeline, monkeypatch):
    project_tags = timeline.project.tagsBin()
    project_tags.addItem(
        tags.create_tag(
            "FrameMain",
            {
                "metadata": {
                    "productType": "frame",
                    "productName": "main",
                    "format": "png",
                }
            },
        )
    )
    monkeypatch.setattr(tags, "get_current_project_name", lambda: "test")
    monkeypatch.setattr(
        tags.ayon_api, "get_project", lambda _name: {"taskTypes": []}
    )

    tags.add_tags_to_workfile()

    names = [item.name() for item in project_tags.items()]
    assert names.count(tags.FRAME_REFERENCE_TAG_NAME) == 1
    assert "FrameMain" not in names


# --- Publish ---


def _publish_frame(
    create_module, timeline, disabled_plate=False, shot_folder=None
):
    """Publish collection of a frame of a clip with too little media
    for the head handle, and the task tag preselected for the plate."""
    track = timeline.add_track("V1")
    item = timeline.add_clip(track, "sh010")
    item.setSourceIn(3)
    item.setSourceOut(52)
    add_task_tag(item, "compositing", "Compositing")
    context = create_shots(create_module, COMP_AND_EDIT)
    add_frame_tag(timeline.sequence, 0)
    refresh(create_module, context)

    publish_context = _publish_context(context)
    if disabled_plate:
        for instance in list(publish_context):
            if instance.data["creator_identifier"] == PLATE_ID:
                publish_context.remove(instance)
        publish_context.data["create_context"] = context
    _collect(publish_context)
    if shot_folder:
        # The shot's folder changed in the publisher
        for shot_data in publish_context.data["editorialSharedData"].values():
            shot_data["folderPath"] = shot_folder
    (frame,) = [
        instance
        for instance in publish_context
        if instance.data["creator_identifier"] == FRAME_ID
    ]
    plugin = load_publish_plugin(
        "collect_frame_reference.py", "CollectFrameReference"
    )
    plugin().process(frame)
    (shot,) = [
        instance
        for instance in publish_context
        if instance.data["creator_identifier"] == SHOT_ID
    ]
    return item, shot, frame


def test_publish_frame_in_shot_with_plate_task(create_module, timeline):
    item, shot, frame = _publish_frame(create_module, timeline)

    # Head handle reduced to the media, the shot range is the same
    assert shot.data["handleStart"] == 3
    assert (frame.data["frameStart"], frame.data["frameEnd"]) == (1001, 1001)
    assert frame.data["folderPath"] == shot.data["folderPath"]
    assert frame.data["task"] == "compositing"
    assert frame.data["trackItem"].guid() == item.guid()
    assert "frame" in frame.data["families"]


def test_publish_frame_with_disabled_plate(create_module, timeline):
    _, _, frame = _publish_frame(create_module, timeline, disabled_plate=True)

    assert frame.data["task"] == "compositing"


def test_publish_frame_to_changed_shot_folder(create_module, timeline):
    _, _, frame = _publish_frame(
        create_module, timeline, shot_folder="/shots/sq01/sh999"
    )

    assert frame.data["folderPath"] == "/shots/sq01/sh999"


def _extract(track_item, frame, output_format, tmp_path):
    context = pyblish.api.Context()
    instance = context.create_instance("imageFrame1006")
    instance.data.update(
        {
            "productName": "imageFrame1006",
            "trackItem": track_item,
            "sequenceFrame": frame,
            "format": output_format,
            "stagingDir": str(tmp_path),
        }
    )
    plugin = load_publish_plugin("extract_frames.py", "ExtractFrames")
    plugin().process(instance)
    (representation,) = instance.data["representations"]
    assert representation["files"] == f"imageFrame1006.{output_format}"
    return tmp_path / representation["files"]


def test_extract_frame_of_sequence(make_shot, pixel_average, tmp_path):
    # Timeline frame 0 is media frame 1021
    item = make_shot(source_in=20, source_out=69)

    output = _extract(item, 5, "exr", tmp_path)

    # The red channel codes the frame, with the gamma of the extractor
    red = pixel_average(output)[0] ** (1 / 0.45)
    assert int(round(red * 1000)) + 1000 == 1026


def test_extract_frame_of_still(make_shot, oiiotool, pixel_average, tmp_path):
    still = tmp_path / "matte.png"
    subprocess.run(
        [
            oiiotool,
            "--pattern",
            "constant:color=0.5,0.25,0.1",
            "320x180",
            "3",
            "-o",
            str(still),
        ],
        check=True,
        capture_output=True,
    )
    item = make_shot(source_in=0, source_out=0, media=str(still))
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()

    output = _extract(item, 0, "png", staging_dir)

    # 8-bit png: 0.5, 0.25 and 0.1 of 255
    assert pixel_average(output) == pytest.approx((128, 64, 26), abs=1)


def test_extract_frame_of_movie(
    make_shot, frame_coded_movie, movie_frame, tmp_path
):
    item = make_shot(source_in=20, source_out=69, media=frame_coded_movie)

    output = _extract(item, 5, "exr", tmp_path)

    assert movie_frame(output) == 25
