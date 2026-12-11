import collections
import copy
import json

from ayon_hiero.api import constants, plugin, lib, tags, task_assignment

from ayon_core.lib import (
    BoolDef,
    EnumDef,
    TextDef,
    UILabelDef,
    NumberDef,
    MaterialSymbolsIcon,
)
from ayon_core.pipeline import AVALON_CONTAINER_ID, AYON_CONTAINER_ID
from ayon_core.pipeline.create import (
    CreatorError,
    CreatedInstance,
    ParentFlags,
)

import hiero


# Used as a key by the creators in order to
# retrieve the instances data into clip markers.
_CONTENT_ID = "hiero_sub_products"

# Tasks the shot folders have on the server, shared by the clip creators.
# Cleared when the instances are collected or created again.
_EXISTING_TASKS = task_assignment.ExistingTasksCache()

# Instance data key set when the user picks the task of a plate or audio.
# Without it the task follows the 'task_assignment' settings: it is
# assigned again when the instances are collected.
_TASK_PICKED_KEY = "taskPickedByUser"


# Shot attributes
CLIP_ATTR_DEFS = [
    EnumDef(
        "fps",
        items=[
            {"value": "from_selection", "label": "From selection"},
            {"value": 23.976, "label": "23.976"},
            {"value": 24, "label": "24"},
            {"value": 25, "label": "25"},
            {"value": 29.97, "label": "29.97"},
            {"value": 30, "label": "30"}
        ],
        label="FPS"
    ),
    NumberDef(
        "workfileFrameStart",
        default=1001,
        label="Workfile start frame"
    ),
    NumberDef(
        "handleStart",
        default=0,
        label="Handle start"
    ),
    NumberDef(
        "handleEnd",
        default=0,
        label="Handle end"
    ),
    NumberDef(
        "frameStart",
        default=0,
        label="Frame start",
        disabled=True,
    ),
    NumberDef(
        "frameEnd",
        default=0,
        label="Frame end",
        disabled=True,
    ),
    NumberDef(
        "clipIn",
        default=0,
        label="Clip in",
        disabled=True,
    ),
    NumberDef(
        "clipOut",
        default=0,
        label="Clip out",
        disabled=True,
    ),
    NumberDef(
        "clipDuration",
        default=0,
        label="Clip duration",
        disabled=True,
    ),
    NumberDef(
        "sourceIn",
        default=0,
        label="Media source in",
        disabled=True,
    ),
    NumberDef(
        "sourceOut",
        default=0,
        label="Media source out",
        disabled=True,
    )
]


class _HieroInstanceCreator(plugin.HiddenHieroCreator):
    """Wrapper class for clip types products.
    """
    skip_discovery = True

    def _add_instance_to_context(self, instance):
        parent_id = instance.get("parent_instance_id")
        if parent_id is not None and ParentFlags is not None:
            instance.set_parent(
                parent_id,
                # Disable if a parent is disabled and delete if a parent
                #   is deleted
                ParentFlags.share_active | ParentFlags.parent_lifetime
            )
        super()._add_instance_to_context(instance)

    def create(self, instance_data, track_item=None):
        """Return a new CreateInstance for new shot from Hiero.

        Args:
            instance_data (dict): global data from original instance
            track_item (Optional[hiero.core.TrackItem]): Clip of the
                instance, set before its attribute definitions are made.

        Return:
            CreatedInstance: The created instance object for the new shot.
        """
        instance_data["newHierarchyIntegration"] = True
        product_type = instance_data.get("productType")
        transient_data = {}
        if track_item is not None:
            transient_data["track_item"] = track_item
        new_instance = CreatedInstance(
            product_base_type=self.product_base_type,
            product_type=product_type or self.product_base_type,
            product_name=instance_data["productName"],
            data=instance_data,
            creator=self,
            transient_data=transient_data,
        )
        self._add_instance_to_context(new_instance)
        new_instance.transient_data["has_promised_context"] = True
        return new_instance

    def update_instances(self, update_list):
        """Store changes of existing instances so they can be recollected.

        Args:
            update_list(List[UpdateData]): Gets list of tuples. Each item
                contain changed instance and it's changes.
        """
        legacy_track_items = []
        for created_inst, _changes in update_list:
            track_item = created_inst.transient_data["track_item"]
            tag = lib.get_trackitem_ayon_tag(track_item)
            if tag is None:
                # Instance was collected from legacy (OpenPype) tag
                legacy_track_items.append(track_item)
                continue

            tag_data = tags.get_tag_data(tag)
            instances_data = tag_data.setdefault(_CONTENT_ID, {})
            instances_data[self.identifier] = created_inst.data_to_store()
            tags.update_tag(tag, {"metadata": tag_data})

        self._convert_legacy_tags(legacy_track_items)

    def remove_instances(self, instances):
        """Remove instance marker from track item.

        Args:
            instance(List[CreatedInstance]): Instance objects which should be
                removed.
        """
        legacy_track_items = []
        for instance in instances:
            track_item = instance.transient_data["track_item"]
            self._remove_instance_from_context(instance)

            tag = lib.get_trackitem_ayon_tag(track_item)
            if tag is None:
                # Instance was collected from legacy (OpenPype) tag
                legacy_track_items.append(track_item)
                continue

            tag_data = tags.get_tag_data(tag)
            instances_data = tag_data.get(_CONTENT_ID, {})
            instances_data.pop(self.identifier, None)

            # Remove markers if deleted all of the instances
            if not instances_data:
                track_item.removeTag(tag)

            # Push edited data in marker
            else:
                tags.update_tag(tag, {"metadata": tag_data})

        self._convert_legacy_tags(legacy_track_items)

    def _convert_legacy_tags(self, track_items):
        """Convert legacy (OpenPype) tag of clips to AYON tag.

        All instances collected from the legacy tag of a clip are stored
        into new AYON tag and the legacy tag is removed.

        Args:
            track_items (List[hiero.core.TrackItem]): Clips with instances
                collected from legacy tag.
        """
        if not track_items:
            return

        track_items_by_clip = {
            track_item.guid(): track_item
            for track_item in track_items
        }
        instances_by_clip = {clip: {} for clip in track_items_by_clip}
        for instance in self.create_context.instances:
            clip_instances = instances_by_clip.get(instance.get("clip_index"))
            if clip_instances is not None:
                clip_instances[instance.creator_identifier] = (
                    instance.data_to_store()
                )

        for clip, track_item in track_items_by_clip.items():
            clip_instances = instances_by_clip[clip]
            # All instances of the clip were removed
            if not clip_instances:
                lib.remove_legacy_tags(track_item)
                continue

            lib.imprint(
                track_item,
                data={
                    _CONTENT_ID: clip_instances,
                    "clip_index": clip,
                }
            )


class HieroShotInstanceCreator(_HieroInstanceCreator):
    """Shot product type creator class"""
    identifier = "io.ayon.creators.hiero.shot"
    product_base_type = "shot"
    product_type = product_base_type
    label = "Editorial Shot"
    icon = MaterialSymbolsIcon("movie")

    def get_instance_attr_defs(self):
        instance_attributes = list(CLIP_ATTR_DEFS)
        instance_attributes.append(
            BoolDef(
                "useSourceResolution",
                label="Set shot resolution from plate",
                tooltip="Is resolution taken from timeline or source?",
                default=False,
            )
        )
        return instance_attributes


class _HieroInstanceClipCreatorBase(_HieroInstanceCreator):
    """ Base clip product creator.
    """
    skip_discovery = True

    def register_callbacks(self):
        self.create_context.add_value_changed_callback(self._on_value_change)

    def _on_value_change(self, event):
        for item in event["changes"]:
            instance = item["instance"]
            if (
                instance is None
                or instance.creator_identifier != self.identifier
            ):
                continue

            changes = item["changes"].get("creator_attributes", {})

            # The user picked the task: keep it when collected again
            if "task" in changes and not instance.get(_TASK_PICKED_KEY):
                instance[_TASK_PICKED_KEY] = True

            if self.product_base_type != "plate" or "review" not in changes:
                continue

            attr_defs = instance.creator_attributes.attr_defs

            review_value = changes["review"]
            reviewable_source = next(
                attr_def
                for attr_def in attr_defs
                if attr_def.key == "reviewableSource"
            )
            reviewable_source.disabled = not review_value

            instance.set_create_attr_defs(attr_defs)

    def get_clip_tasks(self, shot_track_item, folder_path):
        """Tasks a product of the shot can be published to.

        Args:
            shot_track_item (Optional[hiero.core.TrackItem]): Clip of the
                shot, the one with the task tags.
            folder_path (str): Folder path of the shot.

        Returns:
            dict[str, dict[str, str]]: Task data ('{"type": ...}') by
                name: the shot clip's task tags, then the tasks the shot
                already has on the server.
        """
        tag_tasks = {}
        if shot_track_item is not None:
            # The tags 'CollectShot' gives 'CollectClipTagTasks'
            tag_tasks = tags.get_tasks_from_tags(
                lib.get_track_item_tags(shot_track_item)
            )
        existing_tasks = _EXISTING_TASKS.get(self.project_name, folder_path)
        return task_assignment.merge_tasks(tag_tasks, existing_tasks)

    def _get_shot_track_item(self, instance):
        """Clip of the instance's shot, the clip itself without a shot.

        Plates of vertically synced tracks belong to the shot of the hero
        track clip: its task tags are the tasks of the shot.
        """
        parent_id = instance.get("parent_instance_id")
        parent = None
        if parent_id:
            parent = self.create_context.get_instance_by_id(parent_id)
        if parent is not None:
            track_item = parent.transient_data.get("track_item")
            if track_item is not None:
                return track_item
        return instance.transient_data.get("track_item")

    def _get_task_attr_def(self, instance):
        creator_attributes = instance.get("creator_attributes") or {}
        current_task = creator_attributes.get("task")
        tasks = self.get_clip_tasks(
            self._get_shot_track_item(instance),
            instance.get("folderPath"),
        )
        tooltip = (
            "Task the product is published to. Without a task it is"
            " published to the shot folder only. The tasks are the task"
            " tags on the shot's clip and the tasks the shot already has."
        )
        if not tasks:
            tooltip += (
                "\nDrop a task tag on the shot's clip to add a task to it."
            )
        return EnumDef(
            "task",
            label="Task",
            tooltip=tooltip,
            items=task_assignment.get_task_enum_items(tasks, current_task),
            default=task_assignment.NO_TASK,
        )

    def get_attr_defs_for_instance(self, instance):
        parent_instance = instance.creator_attributes.get("parent_instance")

        current_sequence = lib.get_current_sequence()
        if current_sequence is not None:
            gui_tracks = [
                {"value": tr.name(), "label": f"Track: {tr.name()}"}
                for tr in current_sequence.videoTracks()
            ]
        else:
            gui_tracks = []

        instance_attributes = [
            TextDef(
                "parentInstance",
                label="Linked to",
                disabled=True,
                default=parent_instance,
            ),
            self._get_task_attr_def(instance),
        ]

        if self.product_base_type in ("audio", "plate"):
            instance_attributes.append(
                BoolDef(
                    "review",
                    label="Review",
                    tooltip="Switch to reviewable instance",
                    default=False,
                )
            )

        if self.product_base_type == "plate":
            # Review track visibility
            current_review = instance.creator_attributes.get("review", False)

            instance_attributes.extend(
                [
                    EnumDef(
                        "reviewableSource",
                        label="Reviewable Source",
                        tooltip=("Selecting source for reviewable files."),
                        items=(
                            [
                                {
                                    "value": "clip_media",
                                    "label": "[ Clip's media ]",
                                },
                            ]
                            + gui_tracks
                        ),
                        disabled=not current_review,
                    ),
                    EnumDef(
                        "publish_effects",
                        label="Publish clip effects",
                        tooltip="Discover and publish clip effects",
                        items=[
                            {"value": "ignore_effects", "label": "Ignore Effects"},
                            {"value": "publish_effects", "label": "Publish Effects"},
                            {"value": "publish_only_effects", "label": "Publish Only Effects"},
                        ],
                    ),
                ]
            )
        return instance_attributes


class EditorialPlateInstanceCreator(_HieroInstanceClipCreatorBase):
    """Plate product type creator class"""
    identifier = "io.ayon.creators.hiero.plate"
    product_base_type = "plate"
    product_type = product_base_type
    label = "Editorial Plate"
    icon = MaterialSymbolsIcon("camera_roll")


class EditorialAudioInstanceCreator(_HieroInstanceClipCreatorBase):
    """Audio product type creator class"""
    identifier = "io.ayon.creators.hiero.audio"
    product_base_type = "audio"
    product_type = product_base_type
    label = "Editorial Audio"
    icon = MaterialSymbolsIcon("music_note")


class CreateShotClip(plugin.HieroCreator):
    """Publishable clip"""

    identifier = "io.ayon.creators.hiero.clip"
    label = "Create Publishable Clip"
    product_base_type = "editorial"
    product_type = product_base_type
    icon = MaterialSymbolsIcon("movie_edit")
    defaults = ["Main"]

    detailed_description = """
Publishing clips/plate, audio for new shots to project
or updating already created from Hiero. Publishing will create
OTIO file.
"""
    presets = {}

    def apply_settings(self, project_settings):
        self.presets = (
            project_settings["hiero"]["create"][self.__class__.__name__]
        )

    def get_pre_create_attr_defs(self):

        def header_label(text):
            return f"<br><b>{text}</b>"

        tokens_help = """\nUsable tokens:
    {_clip_}: name of used clip
    {_track_}: name of parent track layer
    {_sequence_}: name of parent sequence (timeline)"""

        current_sequence = lib.get_current_sequence()
        if current_sequence is not None:
            gui_tracks = [
                {"value": tr.name(), "label": f"Track: {tr.name()}"}
                for tr in current_sequence.videoTracks()
            ]
        else:
            gui_tracks = []

        plate_product_types = self.presets["plate_product_types"]
        if not plate_product_types:
            plate_product_types = ["plate"]

        return [
            BoolDef(
                "use_selection",
                label="Use only selected clip(s).",
                tooltip=(
                    "When enabled it restricts create process "
                    "to selected clips."
                ),
                default=True
            ),

            # renameHierarchy
            UILabelDef(
                label=header_label("Shot Hierarchy And Rename Settings")
            ),
            TextDef(
                "hierarchy",
                label="Shot Parent Hierarchy",
                tooltip="Parents folder for shot root folder, "
                        "Template filled with *Hierarchy Data* section",
                default=self.presets["hierarchy"],
            ),
            BoolDef(
                "clipRename",
                label="Rename clips",
                tooltip="Renaming selected clips on fly",
                default=self.presets["clipRename"],
            ),
            TextDef(
                "clipName",
                label="Clip Name Template",
                tooltip="template for creating shot names, used for "
                        "renaming (use rename: on)",
                default=self.presets["clipName"],
            ),
            NumberDef(
                "countFrom",
                label="Count sequence from",
                tooltip="Set where the sequence number starts from",
                default=self.presets["countFrom"],
            ),
            NumberDef(
                "countSteps",
                label="Stepping number",
                tooltip="What number is adding every new step",
                default=self.presets["countSteps"],
            ),

            # hierarchyData
            UILabelDef(
                label=header_label("Shot Template Keywords")
            ),
            TextDef(
                "folder",
                label="{folder}",
                tooltip="Name of folder used for root of generated shots.\n"
                        f"{tokens_help}",
                default=self.presets["folder"],
            ),
            TextDef(
                "episode",
                label="{episode}",
                tooltip=f"Name of episode.\n{tokens_help}",
                default=self.presets["episode"],
            ),
            TextDef(
                "sequence",
                label="{sequence}",
                tooltip=f"Name of sequence of shots.\n{tokens_help}",
                default=self.presets["sequence"],
            ),
            TextDef(
                "track",
                label="{track}",
                tooltip=f"Name of timeline track.\n{tokens_help}",
                default=self.presets["track"],
            ),
            TextDef(
                "shot",
                label="{shot}",
                tooltip="Name of shot. '#' is converted to padded number."
                        f"\n{tokens_help}",
                default=self.presets["shot"],
            ),

            # verticalSync
            UILabelDef(
                label=header_label("Vertical Synchronization Of Attributes")
            ),
            BoolDef(
                "vSyncOn",
                label="Enable Vertical Sync",
                tooltip="Switch on if you want clips above "
                        "each other to share its attributes",
                default=self.presets["vSyncOn"],
            ),
            EnumDef(
                "vSyncTrack",
                label="Hero track",
                tooltip="Select driving track name which should "
                        "be mastering all others",
                items=(
                    gui_tracks or [
                        {"value": None, "label": "< nothing to select> "}
                    ]
                ),
            ),
            # publishSettings
            UILabelDef(
                label=header_label("Publish Settings")
            ),
            EnumDef(
                "clipVariant",
                label="Product Variant",
                tooltip="Chose variant which will be then used for "
                        "product name, if <track_name> "
                        "is selected, name of track layer will be used",
                items=['<track_name>', 'main', 'bg', 'fg', 'animatic'],
            ),
            EnumDef(
                "plate_product_type",
                label="Plate Product Type",
                tooltip="How the product will be used",
                items=plate_product_types,
            ),
            EnumDef(
                "reviewableSource",
                label="Reviewable Source",
                tooltip="Generate preview videos on fly, if "
                "'< none >' is defined nothing will be generated.",
                items=[
                    {"value": None, "label": "< none >"},
                    {"value": "clip_media", "label": "[ Clip's media ]"},
                    {
                        "value": "review_track_regex_pattern",
                        "label": "[ Review track regex pattern ]",
                    },
                ] + gui_tracks,
            ),
            TextDef(
                "reviewTrackRegexPattern",
                label="Review track regex pattern",
                tooltip="Attempt to match track names against this regex pattern.",
                default="<track_name>_ref",
            ),
            BoolDef(
                "export_audio",
                label="Include audio",
                tooltip="Process products with corresponding audio",
                default=False,
            ),
            BoolDef(
                "sourceResolution",
                label="Source resolution",
                tooltip="Is resolution taken from timeline or source?",
                default=False,
            ),
            # shotAttr
            UILabelDef(
                label=header_label("Shot Attributes"),
            ),
            NumberDef(
                "workfileFrameStart",
                label="Workfiles Start Frame",
                tooltip="Set workfile starting frame number",
                default=self.presets["workfileFrameStart"],
            ),
            NumberDef(
                "handleStart",
                label="Handle start (head)",
                tooltip="Handle at start of clip",
                default=self.presets["handleStart"],
            ),
            NumberDef(
                "handleEnd",
                label="Handle end (tail)",
                tooltip="Handle at end of clip",
                default=self.presets["handleEnd"],
            ),
        ]

    def create(self, product_name, instance_data, pre_create_data):
        super().create(product_name, instance_data, pre_create_data)

        if len(self.selected) < 1:
            return

        self.log.debug(f"Selected: {self.selected}")

        audio_clips = []
        for audio_track in self.sequence.audioTracks():
            audio_clips.extend(audio_track.items())

        if not audio_clips and pre_create_data.get("export_audio"):
            raise CreatorError(
                "You must have audio in your active "
                "timeline in order to export audio."
            )

        instance_data["task"] = None
        _EXISTING_TASKS.clear()

        # sort selected trackItems by
        sorted_selected_track_items = list()
        unsorted_selected_track_items = list()
        v_sync_track = pre_create_data.get("vSyncTrack", "")
        for _ti in self.selected:
            if _ti.parent().name() in v_sync_track:
                sorted_selected_track_items.append(_ti)
            else:
                unsorted_selected_track_items.append(_ti)

        sorted_selected_track_items.extend(unsorted_selected_track_items)

        shot_creator_id = HieroShotInstanceCreator.identifier
        audio_creator_id = EditorialAudioInstanceCreator.identifier
        plate_creator_id = EditorialPlateInstanceCreator.identifier

        # detect enabled creators for review, plate and audio
        all_creators = {
            shot_creator_id: True,
            plate_creator_id: True,
            audio_creator_id: True,
        }

        # Instances previously generated for the clips
        prev_instances_by_clip = collections.defaultdict(list)
        for instance in self.create_context.instances:
            track_item = instance.transient_data.get("track_item")
            if track_item is not None:
                prev_instances_by_clip[track_item.guid()].append(instance)

        instances = []
        all_shot_instances = {}
        # Clip of each shot, its task tags are the tasks of the shot
        shot_track_items = {}
        vertical_clip_match = {}
        vertical_clip_used = {}

        # Convert all clips first: their shot folder paths are known then
        converted_clips = []
        for idx, track_item in enumerate(sorted_selected_track_items):
            _instance_data = copy.deepcopy(instance_data)
            _instance_data["clip_index"] = track_item.guid()

            # convert track item to timeline media pool item
            publish_clip = plugin.PublishClip(
                track_item,
                vertical_clip_match,
                vertical_clip_used,
                pre_create_data=pre_create_data,
                rename_index=idx,
                data=_instance_data,
            )

            track_item = publish_clip.convert()
            if track_item is None:
                # Ignore input clips that do not convert into a track item
                # from `PublishClip.convert`
                continue

            self.log.info(
                "Processing track item data: {} (index: {})".format(
                    track_item, idx)
            )
            _instance_data.update(publish_clip.tag_data)
            converted_clips.append((track_item, _instance_data))

        # Tasks of all shots on the server in one query
        _EXISTING_TASKS.prefetch(
            self.project_name,
            {data["folderPath"] for _, data in converted_clips},
        )

        for track_item, _instance_data in converted_clips:
            # Delete any existing instances previously generated for the clip.
            for prev_instance in prev_instances_by_clip.pop(
                track_item.guid(), []
            ):
                creator = self.create_context.creators[
                    prev_instance.creator_identifier
                ]
                creator.remove_instances([prev_instance])

            # Create new product(s) instances.
            shot_folder_path = _instance_data["folderPath"]
            shot_instances = all_shot_instances.setdefault(
                shot_folder_path, {})

            # desable shot creator if heroTrack is not enabled
            all_creators[shot_creator_id] = _instance_data.get(
                "heroTrack", False)
            # desable audio creator if audio is not enabled
            all_creators[audio_creator_id] = (
                _instance_data.get("heroTrack", False) and
                pre_create_data.get("export_audio", False)
            )

            clip_instances = {}
            for creator_id, enabled in all_creators.items():
                if not enabled:
                    continue
                creator = self.create_context.creators[creator_id]
                sub_instance_data = copy.deepcopy(_instance_data)
                creator_attributes = sub_instance_data.setdefault(
                    "creator_attributes", {})

                # Shot creation
                if creator_id == shot_creator_id:
                    shot_track_items[shot_folder_path] = track_item
                    track_item_duration = track_item.duration()
                    workfileFrameStart = \
                        sub_instance_data["workfileFrameStart"]

                    sub_instance_data.update(
                        {
                            "variant": "main",
                            "productType": "shot",
                            "productBaseType": "shot",
                            "productName": "shotMain",
                            "label": (
                                f"{sub_instance_data['folderPath']} shotMain"),
                        }
                    )
                    creator_attributes.update(
                        {
                            "workfileFrameStart": sub_instance_data[
                                "workfileFrameStart"
                            ],
                            "handleStart": sub_instance_data["handleStart"],
                            "handleEnd": sub_instance_data["handleEnd"],
                            "frameStart": workfileFrameStart,
                            "frameEnd": (
                                workfileFrameStart + track_item_duration - 1),
                            "clipIn": track_item.timelineIn(),
                            "clipOut": track_item.timelineOut(),
                            "clipDuration": track_item_duration,
                            "sourceIn": track_item.sourceIn(),
                            "sourceOut": track_item.sourceOut(),
                            "useSourceResolution": sub_instance_data["sourceResolution"],
                        }
                    )

                # Plate, Audio
                # insert parent instance data to allow
                # metadata recollection as publish time.
                elif creator_id == plate_creator_id:
                    parenting_data = shot_instances[shot_creator_id]
                    product_type = pre_create_data.get("plate_product_type")
                    sub_instance_data.update({
                        "productType": product_type or "plate",
                        "productBaseType": "plate",
                        "parent_instance_id": parenting_data["instance_id"],
                        "label": (
                            f"{sub_instance_data['folderPath']} "
                            f"{sub_instance_data['productName']}"
                        )
                    })
                    creator_attributes["parentInstance"] = parenting_data[
                        "label"]
                    if sub_instance_data.get("reviewableSource"):
                        creator_attributes.update({
                            "review": True,
                            "reviewableSource": sub_instance_data[
                                "reviewableSource"],
                        })

                elif creator_id == audio_creator_id:
                    sub_instance_data["variant"] = "main"
                    sub_instance_data["productBaseType"] = "audio"
                    sub_instance_data["productType"] = "audio"
                    sub_instance_data["productName"] = "audioMain"

                    parenting_data = shot_instances[shot_creator_id]
                    sub_instance_data.update(
                        {
                            "parent_instance_id": parenting_data["instance_id"],
                            "label": (
                                f"{sub_instance_data['folderPath']} "
                                f"{sub_instance_data['productName']}"
                            )
                        }
                    )
                    creator_attributes["parentInstance"] = parenting_data[
                        "label"]

                    if sub_instance_data.get("reviewableSource"):
                        creator_attributes["review"] = True

                if creator_id != shot_creator_id:
                    creator_attributes["task"] = self._get_default_task(
                        creator,
                        shot_track_items.get(shot_folder_path, track_item),
                        sub_instance_data,
                    )

                instance = creator.create(
                    sub_instance_data, track_item=track_item)
                self._add_instance_to_context(instance)
                instance_data_to_store = instance.data_to_store()
                shot_instances[creator_id] = instance_data_to_store
                clip_instances[creator_id] = instance_data_to_store

            lib.imprint(
                track_item,
                data={
                    _CONTENT_ID: clip_instances,
                    "clip_index": track_item.guid(),
                }
            )
            instances.append(instance)

        return instances

    def _get_default_task(self, creator, shot_track_item, instance_data):
        """Task of a plate or audio by the 'task_assignment' settings.

        Args:
            creator (_HieroInstanceClipCreatorBase): Creator of the product.
            shot_track_item (hiero.core.TrackItem): Clip of the shot.
            instance_data (dict): Data of the instance.

        Returns:
            str: Task name, empty when no task is assigned.
        """
        settings = self.presets.get("task_assignment")
        if not settings or not settings.get("enabled"):
            return task_assignment.NO_TASK

        product_base_type = (
            instance_data.get("productBaseType")
            or creator.product_base_type
        )
        tasks = creator.get_clip_tasks(
            shot_track_item, instance_data.get("folderPath"))
        task_name = task_assignment.get_default_task(
            tasks,
            settings,
            product_base_type=product_base_type,
            product_type=instance_data.get("productType") or product_base_type,
            variant=instance_data.get("variant") or "",
            logger=self.log,
        )
        self.log.debug(
            f"Default task of {instance_data.get('label')}: '{task_name}'"
            f" from tasks {list(tasks)}"
        )
        return task_name

    def _assign_default_task(self, creator_id, data, track_item):
        """Assign the task by the settings unless the user picked it.

        Run on the stored data of a plate or audio before its instance is
        collected: a task tag dropped since, or settings changed since,
        apply to it.

        Args:
            creator_id (str): Creator of the instance.
            data (dict): Instance data, its creator attributes are updated.
            track_item (hiero.core.TrackItem): Clip of the instance.
        """
        if creator_id not in (
            EditorialPlateInstanceCreator.identifier,
            EditorialAudioInstanceCreator.identifier,
        ):
            return
        if data.get(_TASK_PICKED_KEY):
            return

        # Shots are collected first: the shot's clip has the task tags
        shot_track_item = track_item
        parent_id = data.get("parent_instance_id")
        parent = None
        if parent_id:
            parent = self.create_context.get_instance_by_id(parent_id)
        if parent is not None:
            shot_track_item = (
                parent.transient_data.get("track_item") or track_item
            )

        creator = self.create_context.creators[creator_id]
        creator_attributes = data.setdefault("creator_attributes", {})
        creator_attributes["task"] = self._get_default_task(
            creator, shot_track_item, data
        )

    def _create_and_add_instance(self, data, creator_id,
            track_item, instances):
        """
        Args:
            data (dict): The data to re-recreate the instance from.
            creator_id (str): The creator id to use.
            track_item (obj): The associated track item.
            instances (list): Result instance container.

        Returns:
            CreatedInstance: The newly created instance.
        """
        # publish effects backward compatibility (YN-0378)
        creator_attributes = data.get("creator_attributes", {})
        publish_effects = creator_attributes.get("publish_effects")
        if isinstance(publish_effects, bool):
            creator_attributes["publish_effects"] = (
                "publish_effects" if publish_effects else "ignore_effects"
            )

        self._assign_default_task(creator_id, data, track_item)

        creator = self.create_context.creators[creator_id]
        instance = creator.create(data, track_item=track_item)
        self._add_instance_to_context(instance)
        instances.append(instance)
        return instance

    def _get_legacy_instance_data(self, track_item):
        """Instance data of a legacy (OpenPype) tag of the clip, if any.

        Args:
            track_item (obj): The Hiero track_item to inspect.

        Returns:
            Optional[dict]: Instance data, None without a legacy instance.
        """
        tag = lib.get_trackitem_ayon_tag(
            track_item,
            tag_name=constants.LEGACY_OPENPYPE_TAG_NAME,
        )
        if not tag:
            return

        data = tag.metadata().dict()
        # Legacy tag of loaded container is not an instance
        if data.get("tag.id") in {AVALON_CONTAINER_ID, AYON_CONTAINER_ID}:
            return

        instance_data = {
            "clip_index": track_item.guid(),
            "task": None,
            "variant": track_item.parentTrack().name(),
            "extract_audio": False,
        }
        for create_attr in self.get_pre_create_attr_defs():
            key = create_attr.key
            if not isinstance(key, str):
                continue

            if key == "plate_product_type":
                key = "productType"
            instance_data[key] = create_attr.default

        required_key_mapping = {
            "tag.audio": ("extract_audio", bool),
            "tag.heroTrack": ("heroTrack", bool),
            "tag.handleStart": ("handleStart", int),
            "tag.handleEnd": ("handleEnd", int),
            "tag.folderPath": ("folderPath", str),
            "tag.reviewTrack": ("reviewableSource", str),
            "tag.variant": ("variant", str),
            "tag.workfileFrameStart": ("workfileFrameStart", int),
            "tag.sourceResolution": ("sourceResolution", bool),
            "tag.hierarchy": ("hierarchy", str),
            "tag.hierarchyData": ("hierarchyData", json),
            # OpenPype stored folder name as 'asset' or 'asset_name'
            #   and product name as 'subset'
            "tag.asset": ("folderName", str),
            "tag.asset_name": ("folderName", str),
            "tag.active": ("active", bool),
            "tag.subset": ("productName", str),
            "tag.productName": ("productName", str),
            "tag.parents": ("parents", json),
        }

        for key, value in required_key_mapping.items():
            if key not in data:
                continue

            try:
                instance_key, type_cast = value
                if type_cast is bool:
                    instance_data[instance_key] = data[key] == "True"
                elif type_cast is json:
                    conformed_data = data[key].replace("'", "\"")
                    conformed_data = conformed_data.replace('u"', '"')
                    instance_data[instance_key] = json.loads(conformed_data)
                else:
                    instance_data[instance_key] = type_cast(data[key])

            except Exception as error:
                self.log.warning(
                    "Cannot retrieve instance from legacy "
                    f"tag data: {error}."
                )

        if "folderPath" not in instance_data:
            try:
                instance_data["folderPath"] = (
                    "/" + instance_data["hierarchy"] + "/" +
                    instance_data["folderName"]
                )
            except KeyError:
                instance_data["folderPath"] = "unknown"
                instance_data["active"] = False

        if "tag.subset" in data:
            instance_data["variant"] = data["tag.subset"].replace("plate", "")

        if "productName" not in instance_data:
            instance_data["productName"] = "{}{}".format(
                instance_data["productType"] or "plate",
                instance_data["variant"].capitalize()
            )

        for folder in instance_data.get("parents", []):
            if "entity_name" in folder:
                folder["folder_name"] = folder["entity_name"]
            if "entity_type" in folder:
                folder["folder_type"] = folder["entity_type"]

        return instance_data

    def _collect_legacy_instance(self, instance_data, track_item):
        """Collect a legacy instance from previous creator.

        The legacy (OpenPype) tag is not touched during collection. It is
        converted to AYON tag when the collected instances are stored
        with 'update_instances'.

        Args:
            instance_data (dict): Data from '_get_legacy_instance_data'.
            track_item (obj): The Hiero track_item of the legacy tag.
        """
        # Create parent shot instance.
        sub_instance_data = instance_data.copy()
        track_item_duration = track_item.duration()
        workfileFrameStart = \
            sub_instance_data["workfileFrameStart"]
        sub_instance_data.update({
            "variant": "main",
            "productType": "shot",
            "productBaseType": "shot",
            "productName": "shotMain",
            "label": f"{sub_instance_data['folderPath']} shotMain",
            "creator_attributes": {
                "workfileFrameStart": workfileFrameStart,
                "handleStart": sub_instance_data["handleStart"],
                "handleEnd": sub_instance_data["handleEnd"],
                "frameStart": workfileFrameStart,
                "frameEnd": (workfileFrameStart +
                    track_item_duration - 1),
                "clipIn": track_item.timelineIn(),
                "clipOut": track_item.timelineOut(),
                "clipDuration": track_item_duration,
                "sourceIn": track_item.sourceIn(),
                "sourceOut": track_item.sourceOut(),
                "useSourceResolution": sub_instance_data.get("sourceResolution", False),
            }
        })

        shot_creator_id = HieroShotInstanceCreator.identifier
        creator = self.create_context.creators[shot_creator_id]
        instance = creator.create(sub_instance_data, track_item=track_item)
        self._add_instance_to_context(instance)
        parenting_data = instance

        # Create plate/audio instance
        if instance_data["extract_audio"]:
            sub_creators = (
                EditorialPlateInstanceCreator.identifier,
                EditorialAudioInstanceCreator.identifier
            )
        else:
            sub_creators = (
                EditorialPlateInstanceCreator.identifier,
            )

        for sub_creator_id in sub_creators:
            sub_instance_data = instance_data.copy()
            creator = self.create_context.creators[sub_creator_id]
            if sub_creator_id == EditorialAudioInstanceCreator.identifier:
                sub_instance_data.update({
                    "variant": "main",
                    "productType": "audio",
                    "productBaseType": "audio",
                    "productName": "audioMain",
                })

            sub_instance_data.update(
                {
                    "parent_instance_id": parenting_data["instance_id"],
                    "label": (
                        f"{sub_instance_data['folderPath']} "
                        f"{sub_instance_data['productName']}"
                    ),
                    "creator_attributes": {
                        "parentInstance": parenting_data["label"],
                        "reviewableSource": sub_instance_data[
                            "reviewableSource"],
                        "review": False,
                    }
                }
            )
            self._assign_default_task(
                sub_creator_id, sub_instance_data, track_item)

            instance = creator.create(
                sub_instance_data, track_item=track_item)
            self._add_instance_to_context(instance)

    def collect_instances(self):
        """Collect all created instances from current timeline."""
        current_sequence = lib.get_current_sequence()
        if current_sequence:
            all_video_tracks = current_sequence.videoTracks()
        else:
            all_video_tracks = []

        restrict_to_selection = (
            self.project_settings
            ["hiero"]
            ["create"]
            ["CollectShotClip"]
            ["collectSelectedInstance"]
        )

        current_selection = [
            item for item in lib.get_timeline_selection()
            if isinstance(item, hiero.core.TrackItem)  # get only clips
        ]

        self.log.debug(
            "Collect instances from timeline. "
            f"restrict_to_selection setting: {restrict_to_selection} "
            f"current_selection: {current_selection}"
        )

        _EXISTING_TASKS.clear()
        instances = []
        stored_instances = []
        legacy_instances = []
        for video_track in all_video_tracks:
            for track_item in video_track:

                # Should we restrict collection to selected item ?
                # This might be convenient for heavy timelines and
                # can be handled via creator settings.
                # When nothing is selected, collect everything.
                if (restrict_to_selection and current_selection
                    and track_item not in current_selection):
                    continue

                # attempt to get AYON tag data
                tag = lib.get_trackitem_ayon_tag(track_item)
                if not tag:
                    legacy_data = self._get_legacy_instance_data(track_item)
                    if legacy_data is not None:
                        legacy_instances.append((legacy_data, track_item))
                    continue

                tag_data = tags.get_tag_data(tag)
                for creator_id, data in tag_data.get(_CONTENT_ID, {}).items():
                    stored_instances.append((creator_id, data, track_item))

        # Tasks of all shots on the server in one query
        folder_paths = {
            data.get("folderPath") for _, data, _ in stored_instances
        }
        folder_paths.update(data["folderPath"] for data, _ in legacy_instances)
        _EXISTING_TASKS.prefetch(self.project_name, folder_paths)

        for legacy_data, track_item in legacy_instances:
            self._collect_legacy_instance(legacy_data, track_item)

        # Shots first: a plate or audio reads the tasks of its shot's clip
        # (a plate of another track than the shot's with vertical sync)
        shot_creator_id = HieroShotInstanceCreator.identifier
        stored_instances.sort(
            key=lambda item: item[0] != shot_creator_id
        )
        for creator_id, data, track_item in stored_instances:
            self._create_and_add_instance(
                data, creator_id, track_item, instances)

        if restrict_to_selection:
            # Ensure that parent shot instance are enabled.
            # This can happen when vertical_align is enabled
            # but hero track is not part of the collected clips.
            all_shot_ids = {
                inst.id
                for inst in instances
                if inst.data["productBaseType"] == "shot"
            }

            for inst in instances:
                if inst.id in all_shot_ids:
                    continue

                if (
                    inst.data["active"]
                    and inst.data["parent_instance_id"] not in all_shot_ids
                ):
                    raise CreatorError(
                        "Incomplete selection: please select hero track"
                        f' for {inst.data["label"]} instance.'
                    )

        return instances

    def update_instances(self, update_list):
        """Never called, update is handled via _HieroInstanceCreator."""
        pass

    def remove_instances(self, instances):
        """Never called, update is handled via _HieroInstanceCreator."""
        pass
