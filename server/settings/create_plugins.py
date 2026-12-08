from ayon_server.settings import (
    BaseSettingsModel,
    SettingsField,
    task_types_enum,
)


def _clip_product_base_types_enum():
    return [
        {"value": "plate", "label": "Plate (and its effects)"},
        {"value": "audio", "label": "Audio"},
    ]


class TaskAssignmentProfileModel(BaseSettingsModel):
    _layout = "expanded"
    product_base_types: list[str] = SettingsField(
        default_factory=list,
        title="Product base types",
        enum_resolver=_clip_product_base_types_enum,
        description="Effects of a plate get the task of the plate.",
    )
    product_types: list[str] = SettingsField(
        default_factory=list,
        title="Product types",
        description="Product types of the plates, regex supported.",
    )
    variants: list[str] = SettingsField(
        default_factory=list,
        title="Variants",
        description="Product variants (track names), regex supported.",
    )
    task_names: list[str] = SettingsField(
        default_factory=list,
        title="Task names",
        section="Task",
        description=(
            "Picked first, in this order: the first task name the shot "
            "has is the task of the product."
        ),
    )
    task_types: list[str] = SettingsField(
        default_factory=list,
        title="Task types",
        enum_resolver=task_types_enum,
        description=(
            "Without a matching task name, the first task of the first "
            "task type the shot has, in this order."
        ),
    )


class TaskAssignmentModel(BaseSettingsModel):
    """Task of new plate and audio products.

    A plate or audio product can be published to a task of its shot: one
    of the task tags dropped on the shot's clip, or a task the shot already
    has. The creator offers them in the product's 'Task' attribute. With
    this enabled, the profile that matches the product best preselects
    its task; otherwise no task is preselected and the product is
    published to the shot folder unless a task is picked.
    """

    _isGroup = True
    enabled: bool = SettingsField(
        False,
        title="Preselect task",
    )
    profiles: list[TaskAssignmentProfileModel] = SettingsField(
        default_factory=list,
        title="Profiles",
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


class CreatorPluginsSettings(BaseSettingsModel):
    CreateShotClip: CreateShotClipModels = SettingsField(
        default_factory=CreateShotClipModels,
        title="Create Shot Clip"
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
                "profiles": [],
            },
        }
    }
}
