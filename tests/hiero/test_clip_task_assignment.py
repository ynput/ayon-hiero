"""Task of plate, audio and effect products in a real Hiero session.

The task tags dropped on a shot's clip, and the tasks the shot already
has on the server, are offered in the 'Task' creator attribute of the
plate and audio products; the 'task_assignment' settings preselect one.
The publish collectors put the picked task on the plate, audio and
effect instances.

The creators run on a real timeline with a stub create context, without
a server: the server tasks come from a stub of
'ayon_api.get_tasks_by_folder_paths'.
"""

import importlib.util
import os
import subprocess
import types

import pytest
from conftest import load_publish_plugin

CREATE_PLUGIN = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "client",
    "ayon_hiero",
    "plugins",
    "create",
    "create_shot_clip.py",
)

SHOT_ID = "io.ayon.creators.hiero.shot"
PLATE_ID = "io.ayon.creators.hiero.plate"
AUDIO_ID = "io.ayon.creators.hiero.audio"
CLIP_ID = "io.ayon.creators.hiero.clip"

# Server defaults of 'CreateShotClip' ('server/settings/create_plugins.py')
CREATE_SHOT_CLIP_SETTINGS = {
    "hierarchy": "{folder}/{sequence}",
    "clipRename": True,
    "clipName": "{track}{sequence}{shot}",
    "countFrom": 10,
    "countSteps": 10,
    "folder": "shots",
    "episode": "ep01",
    "sequence": "sq01",
    "track": "{_track_}",
    "shot": "sh###",
    "plate_product_types": [],
    "vSyncOn": False,
    "workfileFrameStart": 1001,
    "handleStart": 10,
    "handleEnd": 10,
    "task_assignment": {"enabled": False, "profiles": []},
}

COMP_AND_EDIT = {
    "enabled": True,
    "profiles": [
        {
            "product_base_types": ["plate"],
            "product_types": [],
            "variants": [],
            "task_names": [],
            "task_types": ["Compositing"],
        },
        {
            "product_base_types": ["audio"],
            "product_types": [],
            "variants": [],
            "task_names": ["edit"],
            "task_types": [],
        },
    ],
}


class StubCreateContext:
    """What the Hiero creators use of 'CreateContext', without a server."""

    project_name = "ayon_tests"

    def __init__(self):
        self.creators = {}
        self._instances_by_id = {}

    @property
    def instances(self):
        return list(self._instances_by_id.values())

    def get_instance_by_id(self, instance_id):
        return self._instances_by_id.get(instance_id)

    def creator_adds_instance(self, instance):
        self._instances_by_id[instance.id] = instance

    def creator_removed_instance(self, instance):
        self._instances_by_id.pop(instance.id, None)

    def get_current_project_name(self):
        return self.project_name

    def add_value_changed_callback(self, callback):
        pass

    def __getattr__(self, name):
        # 'instance_values_changed', 'instance_parent_changed', ...
        if name.startswith("instance_"):
            return lambda *args, **kwargs: None
        raise AttributeError(name)


@pytest.fixture
def create_module():
    spec = importlib.util.spec_from_file_location(
        "_ayon_hiero_tests_create_shot_clip", CREATE_PLUGIN
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def server_tasks(monkeypatch):
    """Tasks of the shot folders on the stub server, by folder path."""
    import ayon_api

    server = types.SimpleNamespace(tasks_by_path={}, queries=[])

    def _get_tasks_by_folder_paths(project_name, folder_paths, fields=None):
        server.queries.append(sorted(folder_paths))
        return {
            folder_path: [
                {"name": name, "taskType": task_type}
                for name, task_type in server.tasks_by_path.get(
                    folder_path, {}
                ).items()
            ]
            for folder_path in folder_paths
        }

    monkeypatch.setattr(
        ayon_api, "get_tasks_by_folder_paths", _get_tasks_by_folder_paths
    )
    return server


@pytest.fixture
def timeline(project, frame_coded_sequence, monkeypatch, server_tasks):
    """An empty sequence of the test project, the current one."""
    import hiero.core
    import hiero.ui
    from ayon_hiero.api import lib

    clip = hiero.core.Clip(hiero.core.MediaSource(frame_coded_sequence))
    project.clipsBin().addItem(hiero.core.BinItem(clip))
    sequence = hiero.core.Sequence("task_assignment")
    project.clipsBin().addItem(hiero.core.BinItem(sequence))

    monkeypatch.setattr(lib, "get_current_project", lambda *_a, **_k: project)
    monkeypatch.setattr(
        lib, "get_current_sequence", lambda *_a, **_k: sequence
    )
    monkeypatch.setattr(lib, "get_timeline_selection", lambda: [])
    monkeypatch.setattr(hiero.ui, "activeSequence", lambda: sequence)

    def add_track(name):
        track = hiero.core.VideoTrack(name)
        sequence.addTrack(track)
        return track

    def add_clip(track, name, timeline_in=0, duration=50):
        item = track.createTrackItem(name)
        item.setSource(clip)
        item.setTimelineIn(timeline_in)
        item.setTimelineOut(timeline_in + duration - 1)
        item.setSourceIn(10)
        item.setSourceOut(10 + duration - 1)
        track.addItem(item)
        return item

    return types.SimpleNamespace(
        project=project,
        sequence=sequence,
        add_track=add_track,
        add_clip=add_clip,
    )


@pytest.fixture
def audio_track(timeline, tmp_path):
    """Audio track with a clip: needed to create audio products."""
    import hiero.core

    ffmpeg = os.environ.get("FFMPEG") or "ffmpeg"
    wav = str(tmp_path / "audio.wav")
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-f", "lavfi",
                "-i", "sine=frequency=440:duration=4", wav,
            ],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("`ffmpeg` not found, set FFMPEG")

    clip = hiero.core.Clip(hiero.core.MediaSource(wav))
    timeline.project.clipsBin().addItem(hiero.core.BinItem(clip))
    track = hiero.core.AudioTrack("A1")
    timeline.sequence.addTrack(track)
    item = track.createTrackItem("audio")
    item.setSource(clip)
    item.setTimelineIn(0)
    item.setTimelineOut(49)
    item.setSourceIn(0)
    item.setSourceOut(49)
    track.addItem(item)
    return track


def add_task_tag(track_item, name, task_type):
    """Drop a task tag on the clip, like from the '[Tasks]' tags bin."""
    from ayon_hiero.api import tags

    tag = tags.create_tag(
        name, {"metadata": {"productType": "task", "type": task_type}}
    )
    track_item.addTag(tag)
    return [tag for tag in track_item.tags() if tag.name() == name][-1]


def make_clip_creator(create_module, task_assignment=None):
    settings = dict(CREATE_SHOT_CLIP_SETTINGS)
    if task_assignment is not None:
        settings["task_assignment"] = task_assignment
    project_settings = {
        "hiero": {
            "create": {
                "CreateShotClip": settings,
                "CollectShotClip": {"collectSelectedInstance": False},
            }
        }
    }
    context = StubCreateContext()
    for creator_class in (
        create_module.HieroShotInstanceCreator,
        create_module.EditorialPlateInstanceCreator,
        create_module.EditorialAudioInstanceCreator,
        create_module.CreateShotClip,
    ):
        context.creators[creator_class.identifier] = creator_class(
            project_settings, context
        )
    return context.creators[CLIP_ID]


def run_create(creator, **pre_create_data):
    data = {
        attr_def.key: attr_def.default
        for attr_def in creator.get_pre_create_attr_defs()
        if attr_def.is_value_def
    }
    data.update({"use_selection": False, "clipRename": False})
    data.update(pre_create_data)
    creator.create(
        "editorialMain",
        {"variant": "Main", "folderPath": "/shots", "task": None},
        data,
    )
    return creator.create_context.instances


def products(instances, creator_id):
    return sorted(
        (
            instance
            for instance in instances
            if instance.creator_identifier == creator_id
        ),
        key=lambda instance: instance["variant"],
    )


def task_items(instance):
    attr_def = next(
        attr_def
        for attr_def in instance.creator_attributes.attr_defs
        if attr_def.key == "task"
    )
    return [(item["value"], item["label"]) for item in attr_def.items]


# --- Task tags ---


def test_task_tags_of_clip(timeline):
    from ayon_hiero.api import lib, tags

    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    item.addTag(
        tags.create_tag("lens", {"metadata": {"productType": "lens"}})
    )
    add_task_tag(item, "edit", "Edit")
    lib.imprint(item, data={"clip_index": item.guid()})

    assert tags.get_tasks_from_tags(item.tags()) == {
        "compositing": {"type": "Compositing"},
        "edit": {"type": "Edit"},
    }
    assert list(tags.get_tasks_from_tags(item.tags())) == [
        "compositing",
        "edit",
    ]


def test_legacy_task_tag(timeline):
    import hiero.core
    from ayon_hiero.api import tags

    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    tag = hiero.core.Tag("animation")
    tag.metadata().setValue("tag.family", "task")
    tag.metadata().setValue("tag.type", "Animation")
    item.addTag(tag)

    assert tags.get_tasks_from_tags(item.tags()) == {
        "animation": {"type": "Animation"},
    }


def test_collect_tag_tasks(timeline):
    """'CollectClipTagTasks' gives the shot the same tasks."""
    import pyblish.api

    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    instance = pyblish.api.Context().create_instance("shotMain")
    instance.data["tags"] = list(item.tags())

    plugin_class = load_publish_plugin(
        "collect_tag_tasks.py", "CollectClipTagTasks"
    )
    plugin_class().process(instance)

    assert instance.data["tasks"] == {"compositing": {"type": "Compositing"}}


# --- Default task by the settings ---


@pytest.fixture
def task_assignment():
    from ayon_hiero.api import task_assignment

    return task_assignment


SHOT_TASKS = {
    "compositing": {"type": "Compositing"},
    "comp_extra": {"type": "Compositing"},
    "edit": {"type": "Edit"},
}


def _profile(**kwargs):
    profile = {
        "product_base_types": [],
        "product_types": [],
        "variants": [],
        "task_names": [],
        "task_types": [],
    }
    profile.update(kwargs)
    return profile


def _default(task_assignment, profiles, enabled=True, **product):
    product.setdefault("product_base_type", "plate")
    product.setdefault("product_type", "plate")
    product.setdefault("variant", "V1")
    return task_assignment.get_default_task(
        SHOT_TASKS, {"enabled": enabled, "profiles": profiles}, **product
    )


def test_default_task_disabled(task_assignment):
    profiles = [_profile(task_types=["Compositing"])]

    assert _default(task_assignment, profiles, enabled=False) == ""


def test_default_task_by_type_takes_first_task_of_type(task_assignment):
    profiles = [_profile(task_types=["Paint", "Compositing", "Edit"])]

    assert _default(task_assignment, profiles) == "compositing"


def test_default_task_name_before_type(task_assignment):
    profiles = [
        _profile(task_names=["missing", "Comp_Extra"], task_types=["Edit"])
    ]

    assert _default(task_assignment, profiles) == "comp_extra"


def test_default_task_filters(task_assignment):
    profiles = [
        _profile(product_base_types=["audio"], task_names=["edit"]),
        _profile(product_types=["reference"], task_types=["Edit"]),
        _profile(variants=["V[0-9]+"], task_types=["Compositing"]),
    ]

    assert _default(task_assignment, profiles, variant="main") == ""
    assert _default(task_assignment, profiles) == "compositing"
    assert _default(
        task_assignment, profiles, product_type="reference"
    ) == "edit"
    assert _default(
        task_assignment,
        profiles,
        product_base_type="audio",
        product_type="audio",
        variant="main",
    ) == "edit"


def test_default_task_without_matching_task(task_assignment):
    profiles = [_profile(task_names=["paint"], task_types=["Roto"])]

    assert _default(task_assignment, profiles) == ""


# --- Creator ---


def test_create_preselects_task_by_settings(
    create_module, timeline, audio_track
):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    add_task_tag(item, "edit", "Edit")
    creator = make_clip_creator(create_module, COMP_AND_EDIT)

    instances = run_create(creator, export_audio=True)

    (plate,) = products(instances, PLATE_ID)
    (audio,) = products(instances, AUDIO_ID)
    assert plate.creator_attributes["task"] == "compositing"
    assert audio.creator_attributes["task"] == "edit"
    expected_items = [
        ("", "< No task >"),
        ("compositing", "compositing (Compositing)"),
        ("edit", "edit (Edit)"),
    ]
    assert task_items(plate) == expected_items
    assert task_items(audio) == expected_items
    # The task is stored with the instances in the clip's AYON tag
    assert plate.data_to_store()["creator_attributes"]["task"] == (
        "compositing"
    )


def test_create_disabled_preselects_no_task(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    settings = dict(COMP_AND_EDIT, enabled=False)
    creator = make_clip_creator(create_module, settings)

    instances = run_create(creator)

    (plate,) = products(instances, PLATE_ID)
    assert plate.creator_attributes["task"] == ""
    assert task_items(plate) == [
        ("", "< No task >"),
        ("compositing", "compositing (Compositing)"),
    ]
    # The user picks the task
    plate.creator_attributes["task"] = "compositing"
    assert plate.creator_attributes["task"] == "compositing"


def test_create_without_task_tags(create_module, timeline):
    timeline.add_clip(timeline.add_track("V1"), "sh010")
    creator = make_clip_creator(create_module, COMP_AND_EDIT)

    instances = run_create(creator)

    (plate,) = products(instances, PLATE_ID)
    assert plate.creator_attributes["task"] == ""
    assert task_items(plate) == [("", "< No task >")]
    (shot,) = products(instances, SHOT_ID)
    assert "task" not in shot.creator_attributes


def test_create_offers_existing_shot_tasks(
    create_module, timeline, server_tasks
):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    server_tasks.tasks_by_path["/shots/sq01/sh010"] = {
        "edit": "Edit",
        "compositing": "Compositing",
    }
    settings = {
        "enabled": True,
        "profiles": [_profile(task_types=["Edit"])],
    }
    creator = make_clip_creator(create_module, settings)

    instances = run_create(creator)

    (plate,) = products(instances, PLATE_ID)
    assert plate["folderPath"] == "/shots/sq01/sh010"
    assert plate.creator_attributes["task"] == "edit"
    assert task_items(plate) == [
        ("", "< No task >"),
        ("compositing", "compositing (Compositing)"),
        ("edit", "edit (Edit)"),
    ]


def test_create_queries_server_once(create_module, timeline, server_tasks):
    track = timeline.add_track("V1")
    for index in range(3):
        timeline.add_clip(track, f"sh0{index + 1}0", timeline_in=index * 50)
    creator = make_clip_creator(create_module, COMP_AND_EDIT)

    instances = run_create(creator)

    assert len(products(instances, PLATE_ID)) == 3
    assert server_tasks.queries == [
        ["/shots/sq01/sh010", "/shots/sq01/sh020", "/shots/sq01/sh030"]
    ]


def test_server_error_offers_task_tags(
    create_module, timeline, monkeypatch
):
    import ayon_api

    def _no_server(*_args, **_kwargs):
        raise ConnectionError("no server")

    monkeypatch.setattr(ayon_api, "get_tasks_by_folder_paths", _no_server)
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    creator = make_clip_creator(create_module, COMP_AND_EDIT)

    instances = run_create(creator)

    (plate,) = products(instances, PLATE_ID)
    assert plate.creator_attributes["task"] == "compositing"
    assert task_items(plate) == [
        ("", "< No task >"),
        ("compositing", "compositing (Compositing)"),
    ]


def test_vertical_sync_plate_uses_shot_clip_tasks(create_module, timeline):
    hero = timeline.add_clip(timeline.add_track("V1"), "sh010")
    timeline.add_clip(timeline.add_track("V2"), "sh010_bg")
    add_task_tag(hero, "compositing", "Compositing")
    creator = make_clip_creator(create_module, COMP_AND_EDIT)

    # Vertical sync names the shot of the hero clip with clip renaming
    instances = run_create(
        creator, vSyncOn=True, vSyncTrack="V1", clipRename=True
    )

    (shot,) = products(instances, SHOT_ID)
    plates = products(instances, PLATE_ID)
    assert [plate["variant"] for plate in plates] == ["V1", "V2"]
    for plate in plates:
        assert plate["folderPath"] == shot["folderPath"]
        assert plate.creator_attributes["task"] == "compositing"
        assert task_items(plate) == [
            ("", "< No task >"),
            ("compositing", "compositing (Compositing)"),
        ]


def test_collect_restores_task(create_module, timeline, server_tasks):
    # The shot is on V2: its V1 plate comes first on the timeline
    timeline.add_clip(timeline.add_track("V1"), "sh010_bg")
    hero = timeline.add_clip(timeline.add_track("V2"), "sh010")
    add_task_tag(hero, "compositing", "Compositing")
    instances = run_create(
        make_clip_creator(create_module, COMP_AND_EDIT),
        vSyncOn=True,
        vSyncTrack="V2",
        clipRename=True,
    )
    (shot,) = products(instances, SHOT_ID)
    server_tasks.queries.clear()

    # Open the publisher again: the instances come from the clip tags,
    # the shots first, so the V1 plate reads the task tags of its shot
    creator = make_clip_creator(create_module, COMP_AND_EDIT)
    creator.collect_instances()

    plates = products(creator.create_context.instances, PLATE_ID)
    assert [plate["variant"] for plate in plates] == ["V1", "V2"]
    for plate in plates:
        assert plate.creator_attributes["task"] == "compositing"
        assert ("compositing", "compositing (Compositing)") in task_items(
            plate
        )
    # One server query for all shots
    assert server_tasks.queries == [[shot["folderPath"]]]


def _pick_task(creator, instance, task_name):
    """The user picks the task in the publisher, then it is saved."""
    instance.creator_attributes["task"] = task_name
    product_creator = creator.create_context.creators[
        instance.creator_identifier
    ]
    # The stub context sends no events: send the one of the publisher
    product_creator._on_value_change(
        {
            "changes": [
                {
                    "instance": instance,
                    "changes": {"creator_attributes": {"task": task_name}},
                }
            ]
        }
    )
    product_creator.update_instances([(instance, None)])


def _collect_plate(create_module, task_assignment):
    """Open the publisher again and return the collected plate."""
    creator = make_clip_creator(create_module, task_assignment)
    creator.collect_instances()
    (plate,) = products(creator.create_context.instances, PLATE_ID)
    return plate


def test_collect_assigns_task_by_new_settings(create_module, timeline):
    # Created with the settings off, then the settings are turned on
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "generic", "Generic")
    (plate,) = products(run_create(make_clip_creator(create_module)), PLATE_ID)
    assert plate.creator_attributes["task"] == ""

    plate = _collect_plate(
        create_module,
        {
            "enabled": True,
            "profiles": [
                _profile(product_base_types=["plate"], task_types=["Generic"])
            ],
        },
    )
    assert plate.creator_attributes["task"] == "generic"


def test_collect_assigns_task_of_new_tag(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    run_create(make_clip_creator(create_module, COMP_AND_EDIT))

    add_task_tag(item, "compositing", "Compositing")
    plate = _collect_plate(create_module, COMP_AND_EDIT)
    assert plate.creator_attributes["task"] == "compositing"


def test_collect_settings_off_unassigns_task(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    run_create(make_clip_creator(create_module, COMP_AND_EDIT))

    plate = _collect_plate(create_module, {"enabled": False, "profiles": []})
    assert plate.creator_attributes["task"] == ""


def test_removed_task_tag_unassigns_task(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    tag = add_task_tag(item, "compositing", "Compositing")
    run_create(make_clip_creator(create_module, COMP_AND_EDIT))

    item.removeTag(tag)
    plate = _collect_plate(create_module, COMP_AND_EDIT)
    assert plate.creator_attributes["task"] == ""
    assert task_items(plate) == [("", "< No task >")]


def test_picked_task_kept_without_task_tag(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    tag = add_task_tag(item, "compositing", "Compositing")
    edit_tag = add_task_tag(item, "edit", "Edit")
    creator = make_clip_creator(create_module, COMP_AND_EDIT)
    (plate,) = products(run_create(creator), PLATE_ID)
    assert plate.creator_attributes["task"] == "compositing"
    _pick_task(creator, plate, "edit")

    item.removeTag(tag)
    plate = _collect_plate(create_module, COMP_AND_EDIT)
    assert plate.creator_attributes["task"] == "edit"

    # The picked task stays also when its tag is gone
    item.removeTag(edit_tag)
    plate = _collect_plate(create_module, COMP_AND_EDIT)
    assert plate.creator_attributes["task"] == "edit"
    assert task_items(plate) == [
        ("", "< No task >"),
        ("edit", "edit (not on the shot)"),
    ]


def test_picked_no_task_kept(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    creator = make_clip_creator(create_module, COMP_AND_EDIT)
    (plate,) = products(run_create(creator), PLATE_ID)
    _pick_task(creator, plate, "")

    plate = _collect_plate(create_module, COMP_AND_EDIT)
    assert plate.creator_attributes["task"] == ""


def _add_legacy_tag(track_item, folder_path):
    """OpenPype instance tag, from before the AYON tag."""
    import hiero.core

    legacy_tag = hiero.core.Tag("openpypeData")
    for key, value in {
        "tag.id": "pyblish.avalon.instance",
        "tag.family": "clip",
        "tag.heroTrack": "True",
        "tag.audio": "False",
        "tag.folderPath": folder_path,
        "tag.variant": "V1",
        "tag.workfileFrameStart": "1001",
        "tag.handleStart": "10",
        "tag.handleEnd": "10",
    }.items():
        legacy_tag.metadata().setValue(key, value)
    track_item.addTag(legacy_tag)


def test_collect_legacy_tag_offers_tasks(
    create_module, timeline, server_tasks
):
    track = timeline.add_track("V1")
    item = timeline.add_clip(track, "sh010")
    add_task_tag(item, "compositing", "Compositing")
    _add_legacy_tag(item, "/shots/sq01/sh010")
    _add_legacy_tag(
        timeline.add_clip(track, "sh020", timeline_in=50),
        "/shots/sq01/sh020",
    )
    server_tasks.tasks_by_path["/shots/sq01/sh010"] = {"edit": "Edit"}

    creator = make_clip_creator(create_module, COMP_AND_EDIT)
    creator.collect_instances()

    plates = products(creator.create_context.instances, PLATE_ID)
    plate = next(
        plate for plate in plates
        if plate["folderPath"] == "/shots/sq01/sh010"
    )
    assert len(plates) == 2
    assert plate.creator_attributes["task"] == ""
    assert task_items(plate) == [
        ("", "< No task >"),
        ("compositing", "compositing (Compositing)"),
        ("edit", "edit (Edit)"),
    ]
    # One server query for all shots, legacy ones too
    assert server_tasks.queries == [
        ["/shots/sq01/sh010", "/shots/sq01/sh020"]
    ]


# --- Publish ---


def _publish_context(create_context):
    """Pyblish context of the created instances, like ayon-core makes it.

    ('CollectFromCreateContext' with its 'create_instance')
    """
    import pyblish.api

    context = pyblish.api.Context()
    context.data["hostName"] = "hiero"
    for created in create_context.instances:
        in_data = created.data_to_store()
        product_base_type = in_data["productBaseType"]
        families = list(in_data.get("families") or [])
        families.append(product_base_type)
        instance = context.create_instance(in_data["productName"])
        instance.data.update(
            {
                "publish": True,
                "label": in_data.get("label") or in_data["productName"],
                "name": in_data["productName"],
                "folderPath": in_data["folderPath"],
                "task": in_data["task"],
                "productName": in_data["productName"],
                "productBaseType": product_base_type,
                "productType": in_data["productType"],
                "family": product_base_type,
                "families": families,
                "representations": [],
            }
        )
        for key, value in in_data.items():
            instance.data.setdefault(key, value)
        instance.data["transientData"] = created.transient_data
    return context


def _collect(context):
    plugins = [
        load_publish_plugin("collect_otio_timeline.py", "CollectOTIOTimeline"),
        load_publish_plugin("collect_shots.py", "CollectShot"),
        load_publish_plugin("collect_plates.py", "CollectPlate"),
        load_publish_plugin("collect_audio.py", "CollectEditorialAudio"),
        load_publish_plugin("collect_tag_tasks.py", "CollectClipTagTasks"),
        load_publish_plugin("collect_clip_effects.py", "CollectClipEffects"),
    ]
    for plugin_class in sorted(plugins, key=lambda plugin: plugin.order):
        plugin = plugin_class()
        if plugin_class.__name__ == "CollectOTIOTimeline":
            plugin.process(context)
            continue
        families = set(plugin_class.families)
        for instance in list(context):
            instance_families = {instance.data["family"]}
            instance_families.update(instance.data.get("families") or [])
            if families & instance_families:
                plugin.process(instance)


def _by_base_type(context, product_base_type):
    return [
        instance
        for instance in context
        if instance.data["productBaseType"] == product_base_type
    ]


def test_publish_collects_task(create_module, timeline, audio_track):
    track = timeline.add_track("V1")
    item = timeline.add_clip(track, "sh010")
    add_task_tag(item, "compositing", "Compositing")
    add_task_tag(item, "edit", "Edit")
    track.createEffect("Grade", trackItem=item)
    creator = make_clip_creator(create_module, COMP_AND_EDIT)
    run_create(creator, export_audio=True)
    (plate,) = products(creator.create_context.instances, PLATE_ID)
    plate.creator_attributes["publish_effects"] = "publish_effects"
    context = _publish_context(creator.create_context)

    _collect(context)

    (shot,) = _by_base_type(context, "shot")
    (plate,) = _by_base_type(context, "plate")
    (audio,) = _by_base_type(context, "audio")
    (effect,) = _by_base_type(context, "effect")
    assert shot.data["task"] is None
    assert shot.data["tasks"] == {
        "compositing": {"type": "Compositing"},
        "edit": {"type": "Edit"},
    }
    assert plate.data["task"] == "compositing"
    assert audio.data["task"] == "edit"
    # Effects of the plate are published to the plate's task
    assert effect.data["task"] == "compositing"
    assert effect.data["folderPath"] == plate.data["folderPath"]


def test_publish_without_task(create_module, timeline):
    item = timeline.add_clip(timeline.add_track("V1"), "sh010")
    add_task_tag(item, "compositing", "Compositing")
    creator = make_clip_creator(create_module)
    run_create(creator)
    context = _publish_context(creator.create_context)

    _collect(context)

    (plate,) = _by_base_type(context, "plate")
    assert plate.data["task"] is None


# --- Validation ---


def _validate(instance):
    plugin_class = load_publish_plugin(
        "validate_clip_task.py", "ValidateClipTask"
    )
    plugin_class().process(instance)


@pytest.fixture
def clip_products():
    import pyblish.api

    context = pyblish.api.Context()
    shot = context.create_instance("shotMain")
    shot.data.update(
        {
            "instance_id": "shot-id",
            "tasks": {"compositing": {"type": "Compositing"}},
        }
    )
    instances = {}
    for product_base_type in ("plate", "audio", "effect"):
        instance = context.create_instance(f"{product_base_type}Main")
        instance.data.update(
            {
                "label": f"/shots/sq01/sh010 {product_base_type}Main",
                "folderPath": "/shots/sq01/sh010",
                "parent_instance_id": "shot-id",
                "family": product_base_type,
                "families": [product_base_type],
            }
        )
        instances[product_base_type] = instance
    return instances


@pytest.mark.parametrize("product_base_type", ["plate", "audio", "effect"])
def test_validate_task_of_shot(clip_products, product_base_type):
    instance = clip_products[product_base_type]

    instance.data["task"] = None
    _validate(instance)
    instance.data["task"] = "compositing"
    _validate(instance)
    # A task the shot already has on the server
    instance.data["task"] = "edit"
    instance.data["taskEntity"] = {"name": "edit", "taskType": "Edit"}
    _validate(instance)


@pytest.mark.parametrize("product_base_type", ["plate", "audio", "effect"])
def test_validate_task_not_on_shot(clip_products, product_base_type):
    from ayon_core.pipeline import PublishValidationError

    instance = clip_products[product_base_type]
    instance.data["task"] = "paint"

    with pytest.raises(PublishValidationError, match="'paint'") as error:
        _validate(instance)
    assert "`compositing`" in error.value.description


# --- Task created by the publish ---


def test_task_entity_of_task_created_by_publish(monkeypatch):
    """A new task on an existing shot gets to the version of the product.

    'ExtractHierarchyToAYON' creates the task, but fills the task entity
    only of instances without a folder entity.
    """
    import ayon_api
    import pyblish.api

    queries = []

    def _get_tasks(project_name, folder_ids=None, **_kwargs):
        queries.append(sorted(folder_ids))
        return [
            {
                "id": "task-id",
                "name": "Imgest",
                "taskType": "Generic",
                "folderId": "shot-id",
            }
        ]

    monkeypatch.setattr(ayon_api, "get_tasks", _get_tasks)
    plugin = load_publish_plugin(
        "extract_clip_task_entity.py", "ExtractClipTaskEntity"
    )

    context = pyblish.api.Context()
    context.data["projectName"] = "ayon_tests"
    context.data["projectEntity"] = {
        "name": "ayon_tests",
        "taskTypes": [{"name": "Generic", "shortName": "gen"}],
    }
    shot_folder = {"id": "shot-id", "path": "/shots/sq01/sh010"}
    existing_task = {"id": "existing-id", "name": "imgest"}

    def _add(name, product_base_type, **data):
        instance = context.create_instance(name)
        instance.data.update(
            {
                "productBaseType": product_base_type,
                "folderEntity": shot_folder,
                "task": "imgest",
                "taskEntity": None,
                "anatomyData": {},
            }
        )
        instance.data.update(data)
        return instance

    created = [_add(name, name) for name in ("plate", "audio", "effect")]
    shot = _add("shot", "shot")
    with_task = _add("withTask", "plate", taskEntity=existing_task)
    no_folder = _add("noFolder", "plate", folderEntity=None)
    missing = _add("missing", "plate", task="paint")
    no_task = _add("noTask", "plate", task=None)

    plugin().process(context)

    # One query for all products
    assert queries == [["shot-id"]]
    for instance in created:
        assert instance.data["taskEntity"]["id"] == "task-id"
        assert instance.data["anatomyData"]["task"] == {
            "name": "Imgest",
            "type": "Generic",
            "short": "gen",
        }
    assert with_task.data["taskEntity"] is existing_task
    for instance in (shot, no_folder, missing, no_task):
        assert instance.data["taskEntity"] is None
        assert instance.data["anatomyData"] == {}
