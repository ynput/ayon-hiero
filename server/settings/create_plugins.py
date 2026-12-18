import re

from pydantic import validator
from ayon_server.settings import BaseSettingsModel, SettingsField


def _clip_product_base_types_enum():
    return [
        {"value": "plate", "label": "Plate (and its effects)"},
        {"value": "audio", "label": "Audio"},
        {"value": "image", "label": "Image (Frame Reference)"},
    ]


class DefaultTaskModel(BaseSettingsModel):
    _layout = "compact"
    product_base_type: str = SettingsField(
        "plate",
        title="Product base type",
        enum_resolver=_clip_product_base_types_enum,
    )
    default_task: str = SettingsField(
        "",
        title="Default task",
        description=(
            "Task name, or a regex pattern matching the whole task name,"
            " case-insensitive, e.g. 'comp' or 'comp.*'. The first task"
            " tag on the shot's clip that matches is preselected."
        ),
    )

    @validator("default_task")
    def validate_default_task(cls, value):
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"Default task '{value}' is not a regex: {exc}")
        return value


class TaskAssignmentModel(BaseSettingsModel):
    """Task preselected for new plate, audio and frame reference products.

    A plate, audio or frame reference (image) product can be published to
    a task of its shot: one of the task tags dropped on the shot's clip,
    offered in the product's 'Task' attribute. With this enabled, the
    default task of the product base type is preselected when the product
    is created. A task the user picks is kept. Otherwise no task is
    preselected and the product is published to the shot folder unless a
    task is picked; a frame reference without its own default task takes
    the task of the shot's plate.
    """

    _isGroup = True
    enabled: bool = SettingsField(
        False,
        title="Preselect task",
    )
    default_tasks: list[DefaultTaskModel] = SettingsField(
        default_factory=list,
        title="Default tasks",
    )


class CreateShotClipModels(BaseSettingsModel):
    hierarchy: str = SettingsField(
        "{folder}/{sequence}",
        title="Shot parent hierarchy",
        section="Shot Hierarchy And Rename Settings"
    )
    clipRename: bool = SettingsField(
        True,
        title="Rename clips"
    )
    clipName: str = SettingsField(
        "{track}{sequence}{shot}",
        title="Clip name template"
    )
    countFrom: int = SettingsField(
        10,
        title="Count sequence from"
    )
    countSteps: int = SettingsField(
        10,
        title="Stepping number"
    )

    folder: str = SettingsField(
        "shots",
        title="{folder}",
        section="Shot Template Keywords"
    )
    episode: str = SettingsField(
        "ep01",
        title="{episode}"
    )
    sequence: str = SettingsField(
        "sq01",
        title="{sequence}"
    )
    track: str = SettingsField(
        "{_track_}",
        title="{track}"
    )
    shot: str = SettingsField(
        "sh###",
        title="{shot}"
    )

    plate_product_types: list[str] = SettingsField(
        default_factory=list,
        title="Plate Product types",
        description="Optional list of product types for plate products."
    )

    vSyncOn: bool = SettingsField(
        False,
        title="Enable Vertical Sync",
        section="Vertical Synchronization Of Attributes"
    )

    workfileFrameStart: int = SettingsField(
        1001,
        title="Workfiles Start Frame",
        section="Shot Attributes"
    )
    handleStart: int = SettingsField(
        10,
        title="Handle start (head)"
    )
    handleEnd: int = SettingsField(
        10,
        title="Handle end (tail)"
    )
    task_assignment: TaskAssignmentModel = SettingsField(
        default_factory=TaskAssignmentModel,
        title="Product task assignment",
        section="Product Task",
    )


class CollectShotClipInstancesModels(BaseSettingsModel):
    collectSelectedInstance: bool = SettingsField(
        False,
        title="Collect only instances from selected clips.",
        description=(
            "This feature allows to restrict instance "
            "collection to selected timeline clips "
            "in the active sequence."
        )
    )


class CreateFrameReferenceModel(BaseSettingsModel):
    """Image products of the frames tagged 'Frame Reference'.

    A 'Frame Reference' tag on a frame above a shot clip publishes that
    frame as an image product of the shot. Disabled, the tags are not
    looked for, and the creator is not offered in the publisher.
    """

    enabled: bool = SettingsField(True, title="Enabled")


class CreatorPluginsSettings(BaseSettingsModel):
    CreateShotClip: CreateShotClipModels = SettingsField(
        default_factory=CreateShotClipModels,
        title="Create Shot Clip"
    )

    CreateFrameReference: CreateFrameReferenceModel = SettingsField(
        default_factory=CreateFrameReferenceModel,
        title="Create Frame Reference",
    )

    CollectShotClip: CollectShotClipInstancesModels = SettingsField(
        default_factory=CollectShotClipInstancesModels,
        title="Collect Shot Clip instances"
    )


DEFAULT_CREATE_SETTINGS = {
    "create": {
        "CreateShotClip": {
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
            "vSyncOn": False,
            "workfileFrameStart": 1001,
            "handleStart": 10,
            "handleEnd": 10,
            "task_assignment": {
                "enabled": False,
                "default_tasks": [],
            },
        },
        "CreateFrameReference": {
            "enabled": True,
        },
    }
}
