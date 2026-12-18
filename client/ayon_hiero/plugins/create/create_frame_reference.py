"""Image products of the 'Frame Reference' tags on the timeline."""

from ayon_core.lib import EnumDef, MaterialSymbolsIcon, UILabelDef
from ayon_core.pipeline.create import (
    AutoCreator,
    CreatedInstance,
    Creator,
    CreatorError,
    ParentFlags,
    TaskNotSetError,
    TemplateFillError,
)

from ayon_hiero.api import lib, tags, task_assignment

SHOT_CREATOR_ID = "io.ayon.creators.hiero.shot"
PLATE_CREATOR_ID = "io.ayon.creators.hiero.plate"
FRAME_REFERENCE_CREATOR_ID = "io.ayon.creators.hiero.frame_reference"

# Variant of a frame without one typed by the user, 'imageFrame1012'
DEFAULT_VARIANT = "frame"

HOW_TO = """Publish a frame of a shot as an image product of the shot, e.g. a
still reference for comp or a matte painting.

Two ways to add a frame:
- Move the playhead of the viewer over a clip created as a shot and
  press 'Create' here. The frame under the playhead gets a
  'Frame Reference' tag.
- Drop the 'Frame Reference' tag from the Tags panel on the viewer over
  a shot clip and pick 'Tag this frame'.

Each tagged frame is one image product of the topmost shot under it,
named by the frame of the shot: the variant is followed by the frame
number, 'frame' makes 'imageFrame1012', 'matte' makes 'imageMatte1012'.
It follows its tag and shot on each refresh. Removing the instance
removes its tag from the timeline.
"""

# Shown in the options of the 'Frame Reference' creator of the publisher
WORKFLOW = """**How it works**

Move the viewer's playhead over a clip created as a shot and press
**Create**: the frame under the playhead gets a *Frame Reference* tag and
is published as an image product of the topmost shot under it.

The variant is followed by the frame of the shot: *frame* makes
*imageFrame1012*, *matte* makes *imageMatte1012*.

**Interactively:** drop the *Frame Reference* tag from the Tags panel
on the viewer over a shot clip and pick **Tag this frame**.

Removing the instance removes its tag from the timeline.
"""

# Key of the instance data in the json metadata of the tag
_INSTANCE_KEY = "frame_reference_instance"

# Data that follow the tag and its shot on each refresh
_ANCHOR_KEYS = (
    "folderPath",
    "parent_instance_id",
    "clip_index",
    "sequenceFrame",
    "shotFrame",
    "format",
)


def get_frame_reference_tags(sequence):
    """Tags of the sequence that publish a frame, in timeline order."""
    frame_tags = [
        tag for tag in sequence.tags() if tags.is_frame_reference_tag(tag)
    ]
    return sorted(frame_tags, key=lambda tag: tag.inTime())


def get_frame_variant(variant, shot_frame, previous_frame=None):
    """Variant of a frame: the variant followed by the shot frame.

    A frame number the variant ends with already, the shot frame or the
    previous one of a moved tag, is replaced, so 'matte' and 'matte1012'
    both make 'matte1020' on frame 1020.

    Args:
        variant (Optional[str]): Variant typed by the user or stored.
        shot_frame (Union[int, str]): Frame of the shot, an empty string
            when it is not known yet (the publisher's product name
            preview).
        previous_frame (Optional[int]): Shot frame the variant was made
            for.

    Returns:
        str: Variant ending with the shot frame.
    """
    base = variant or DEFAULT_VARIANT
    for frame in (previous_frame, shot_frame):
        if frame is None or frame == "":
            continue
        suffix = str(frame)
        if base.endswith(suffix) and len(base) > len(suffix):
            base = base[: -len(suffix)]
            break
    return f"{base}{shot_frame}"


def get_shot_tasks(track_item):
    """Tasks of a shot: the task tags of its clip, by name, in order."""
    if track_item is None:
        return {}
    return tags.get_tasks_from_tags(lib.get_track_item_tags(track_item))


def get_playhead_frame(sequence):
    """Frame of the sequence under the playhead of the viewer.

    Returns:
        Optional[int]: None when the viewer does not show the sequence.
    """
    import hiero.ui

    viewer = hiero.ui.currentViewer()
    if viewer is None:
        return None
    player = viewer.player()
    shown = player.sequence() if player is not None else None
    if shown is None or shown.name() != sequence.name():
        return None
    return int(viewer.time())


def find_shot(frame, shots):
    """Shot whose clip covers a frame of the sequence.

    Args:
        frame (int): Frame of the sequence.
        shots (list[tuple[CreatedInstance, hiero.core.TrackItem]]): Shot
            instances and their clips.

    Returns:
        Optional[tuple[CreatedInstance, hiero.core.TrackItem]]: The shot of
            the topmost track when clips of several shots cover the frame,
            None when no shot does.
    """
    covering = [
        (instance, track_item)
        for instance, track_item in shots
        if track_item.timelineIn() <= frame <= track_item.timelineOut()
    ]
    if not covering:
        return None
    return max(
        covering,
        key=lambda shot: shot[1].parentTrack().trackIndex(),
    )


def get_shot_frame(frame, shot_instance, track_item):
    """Frame of the shot range at a frame of the sequence.

    The first frame of the clip is the shot's 'workfileFrameStart', the
    'frameStart' the shot is published with; the handles are outside of
    that range and do not shift it, even when the media is too short for
    them.

    Args:
        frame (int): Frame of the sequence.
        shot_instance (CreatedInstance): Shot instance of the clip.
        track_item (hiero.core.TrackItem): Clip of the shot.

    Returns:
        int: Frame of the shot.
    """
    creator_attributes = shot_instance["creator_attributes"]
    frame_start = creator_attributes.get("workfileFrameStart")
    if frame_start is None:
        frame_start = creator_attributes["frameStart"]
    return int(frame_start) + int(frame) - int(track_item.timelineIn())


class CreateFrameReference(AutoCreator):
    """Image product of each 'Frame Reference' tag above a shot clip.

    A 'Frame Reference' tag on a frame of the timeline, above a clip
    created as a shot, publishes that frame of the clip as an image product
    of the shot, one product per tag ('imageFrame1012'). The tag is dropped
    on the viewer by the user or put under the playhead by
    'CreateFrameReferenceAtPlayhead'.

    The instances are made and kept up to date on each publisher refresh
    and when shots are created, so the user only enables or disables them.
    Each one is a child of its shot and keeps its data in its tag: removing
    the instance removes the tag from the timeline. A tag that is not above
    a shot clip makes no instance.
    """

    settings_category = "hiero"

    identifier = FRAME_REFERENCE_CREATOR_ID
    label = "Frame Reference"
    product_base_type = "image"
    product_type = product_base_type
    icon = MaterialSymbolsIcon("image")

    # 'task_assignment' settings of 'CreateShotClip'
    task_assignment = None

    def __init__(self, *args, **kwargs):
        # Clips of the shots by guid, for the tasks of the frames
        self._shot_track_items = {}
        super().__init__(*args, **kwargs)

    def apply_settings(self, project_settings):
        super().apply_settings(project_settings)
        hiero_settings = project_settings.get("hiero") or {}
        create_settings = hiero_settings.get("create") or {}
        self.task_assignment = (
            create_settings.get("CreateShotClip") or {}
        ).get("task_assignment")

    def register_callbacks(self):
        self.create_context.add_instances_added_callback(
            self._on_instances_added
        )
        self.create_context.add_value_changed_callback(self._on_value_changed)

    def _on_instances_added(self, event):
        """Anchor the tags to the shots made by 'Create Publishable Clip'."""
        if any(
            instance.creator_identifier == SHOT_CREATOR_ID
            for instance in event["instances"]
        ):
            self.create()

    def _on_value_changed(self, event):
        """Follow a shot whose start frame or folder changes, keep the
        frame number in the variant a user types."""
        refresh = False
        for item in event["changes"]:
            instance = item["instance"]
            if instance is None:
                continue
            changes = item["changes"]
            if instance.creator_identifier == self.identifier:
                if "variant" in changes:
                    self._update_variant(instance)
            elif instance.creator_identifier == SHOT_CREATOR_ID and (
                "folderPath" in changes
                or "workfileFrameStart"
                in (changes.get("creator_attributes") or {})
            ):
                refresh = True
        if refresh:
            self.create()

    def get_attr_defs_for_instance(self, instance):
        creator_attributes = instance.get("creator_attributes") or {}
        current_task = creator_attributes.get("task")
        tasks = get_shot_tasks(
            self._shot_track_items.get(instance.get("clip_index"))
        )
        tooltip = (
            "Task the frame is published to. Without a task it is"
            " published to the shot folder only. The tasks are the task"
            " tags on the shot's clip."
        )
        if not tasks:
            tooltip += (
                "\nDrop a task tag on the shot's clip to add a task to it."
            )
        return [
            EnumDef(
                "task",
                label="Task",
                tooltip=tooltip,
                items=task_assignment.get_task_enum_items(tasks, current_task),
                default=task_assignment.NO_TASK,
            )
        ]

    def get_product_name(
        self,
        project_name,
        folder_entity,
        task_entity,
        variant,
        host_name=None,
        instance=None,
        project_entity=None,
        product_type=None,
    ):
        """Product name of a variant typed in the publisher, with the frame
        number of the instance."""
        if instance is not None and instance.get("shotFrame") is not None:
            shot_frame = instance["shotFrame"]
            return self._get_frame_product_name(
                get_frame_variant(variant, shot_frame, shot_frame)
            )
        return super().get_product_name(
            project_name,
            folder_entity,
            task_entity,
            variant,
            host_name=host_name,
            instance=instance,
            project_entity=project_entity,
            product_type=product_type,
        )

    def collect_instances(self):
        sequence = lib.get_current_sequence()
        if sequence is None:
            return

        collected = set()
        for tag in get_frame_reference_tags(sequence):
            data = tags.get_tag_data(tag).get(_INSTANCE_KEY)
            # A copied tag shares the data of its original, 'create'
            #   gives it an instance of its own
            if (
                not data
                or not data.get("productName")
                or data.get("instance_id") in collected
            ):
                continue
            collected.add(data.get("instance_id"))
            self._add_instance(data, tag, sequence)

    def create(self):
        """Make, move or drop the instances of the tags.

        Runs after all instances are collected, so the shots are known.
        """
        sequence = lib.get_current_sequence()
        if sequence is None:
            return

        instances_by_id = {
            instance.id: instance
            for instance in self.create_context.instances
            if instance.creator_identifier == self.identifier
        }
        frame_tags = get_frame_reference_tags(sequence)
        if not frame_tags and not instances_by_id:
            # Nothing tagged, the usual case: skip looking for the shots
            return

        shots = self._get_shots()
        anchored = set()
        for tag in frame_tags:
            tag_data = tags.get_tag_data(tag, legacy=True)
            frame = int(tag.inTime())
            shot = find_shot(frame, shots)

            stored = tag_data.get(_INSTANCE_KEY) or {}
            instance = None
            if stored.get("instance_id") not in anchored:
                instance = instances_by_id.get(stored.get("instance_id"))

            if shot is None:
                if instance is not None:
                    # Keep the tag and its data, only hide the instance;
                    #   a copy of the tag above a shot gets it again
                    self._remove_instance_from_context(instance)
                    instances_by_id.pop(instance.id)
                self.log.warning(
                    f"'{tag.name()}' tag on frame {frame} of"
                    f" '{sequence.name()}' is not above a shot clip,"
                    " no product is published for it."
                )
                continue

            anchor = self._get_anchor_data(frame, tag_data, *shot)
            if instance is None:
                if stored and stored.get("instance_id") not in anchored:
                    # The tag is above a shot again
                    instance = self._add_instance(stored, tag, sequence)
                else:
                    instance = self._new_instance(anchor, tag, sequence)
                    self._store_instance(instance)
                    anchored.add(instance.id)
                    continue

            anchored.add(instance.id)
            instance.transient_data["tag"] = tag
            if self._update_anchor(instance, anchor):
                self._store_instance(instance)
            self._update_task_attr_def(instance)

        # Tags removed from the timeline
        for instance_id, instance in instances_by_id.items():
            if instance_id not in anchored:
                self._remove_instance_from_context(instance)

    def create_at_frame(self, sequence, frame, variant=None):
        """Tag a frame of the sequence and make its instance.

        Used by 'CreateFrameReferenceAtPlayhead'.

        Args:
            sequence (hiero.core.Sequence): Current sequence.
            frame (int): Frame of the sequence.
            variant (Optional[str]): Variant typed by the user, followed
                by the frame number of the shot.

        Returns:
            CreatedInstance: Instance of the frame.

        Raises:
            CreatorError: No shot clip covers the frame, or the frame has
                a 'Frame Reference' tag already.
        """
        shot = find_shot(frame, self._get_shots())
        if shot is None:
            raise CreatorError(
                f"No shot clip under the playhead (frame {frame} of"
                f" '{sequence.name()}'). Move the playhead over a clip"
                " created as a shot by 'Create Publishable Clip'."
            )
        for tag in get_frame_reference_tags(sequence):
            if int(tag.inTime()) == frame:
                raise CreatorError(
                    f"Frame {frame} of '{sequence.name()}' has a"
                    f" '{tag.name()}' tag already, its product is in the"
                    " publisher."
                )

        tag = tags.add_frame_reference_tag(sequence, frame)
        anchor = self._get_anchor_data(
            frame, tags.get_tag_data(tag, legacy=True), *shot
        )
        instance = self._new_instance(anchor, tag, sequence, variant)
        self._store_instance(instance)
        return instance

    def update_instances(self, update_list):
        for instance, _changes in update_list:
            self._store_instance(instance)

    def remove_instances(self, instances):
        """Remove the instances and their tags from the timeline."""
        for instance in instances:
            self._remove_instance_from_context(instance)
            tag = instance.transient_data.get("tag")
            sequence = instance.transient_data.get("sequence")
            if tag is not None and sequence is not None:
                sequence.removeTag(tag)

    def _get_shots(self):
        """Shot instances of the context and their clips."""
        shots = []
        for instance in self.create_context.instances:
            if instance.creator_identifier != SHOT_CREATOR_ID:
                continue
            track_item = instance.transient_data.get("track_item")
            if track_item is not None:
                shots.append((instance, track_item))
                self._shot_track_items[track_item.guid()] = track_item
        return shots

    def _get_anchor_data(self, frame, tag_data, shot_instance, track_item):
        return {
            "folderPath": shot_instance["folderPath"],
            "parent_instance_id": shot_instance.id,
            "clip_index": track_item.guid(),
            "sequenceFrame": frame,
            "shotFrame": get_shot_frame(frame, shot_instance, track_item),
            "format": tag_data.get("format") or "png",
        }

    def _new_instance(self, anchor, tag, sequence, variant=None):
        variant = get_frame_variant(variant, anchor["shotFrame"])
        data = dict(anchor)
        data.update(
            {
                "task": None,
                "variant": variant,
                "productName": self._get_frame_product_name(variant),
                "newHierarchyIntegration": True,
                "creator_attributes": {
                    "task": self._get_default_task(anchor["clip_index"]),
                },
            }
        )
        data["label"] = self._get_label(data)
        return self._add_instance(data, tag, sequence)

    def _get_default_task(self, clip_index):
        """Task of a new frame: its default task of the settings, else the
        task of the shot's plate."""
        task_name = task_assignment.get_default_task(
            get_shot_tasks(self._shot_track_items.get(clip_index)),
            self.task_assignment,
            self.product_base_type,
        )
        if task_name:
            return task_name
        for instance in self.create_context.instances:
            if (
                instance.creator_identifier == PLATE_CREATOR_ID
                and instance.get("clip_index") == clip_index
            ):
                creator_attributes = instance.get("creator_attributes") or {}
                return (
                    creator_attributes.get("task") or task_assignment.NO_TASK
                )
        return task_assignment.NO_TASK

    def _update_anchor(self, instance, anchor):
        """Follow the tag and its shot.

        The variant keeps what the user typed, with the new frame number.

        Returns:
            bool: Anything changed.
        """
        previous_frame = instance.get("shotFrame")
        changed = False
        for key in _ANCHOR_KEYS:
            if instance.get(key) != anchor[key]:
                instance[key] = anchor[key]
                changed = True

        variant = get_frame_variant(
            instance["variant"], anchor["shotFrame"], previous_frame
        )
        if instance["variant"] != variant:
            instance["variant"] = variant
            changed = True

        if changed:
            instance["productName"] = self._get_frame_product_name(variant)
            instance["label"] = self._get_label(instance)
            if instance.parent_instance_id != anchor["parent_instance_id"]:
                instance.set_parent(
                    anchor["parent_instance_id"], self._parent_flags()
                )
        return changed

    def _update_variant(self, instance):
        """Add the frame number to a variant typed in the publisher."""
        shot_frame = instance.get("shotFrame")
        if shot_frame is None:
            return
        variant = get_frame_variant(
            instance["variant"], shot_frame, shot_frame
        )
        product_name = self._get_frame_product_name(variant)
        if (
            instance["variant"] != variant
            or instance["productName"] != product_name
        ):
            instance["variant"] = variant
            instance["productName"] = product_name
            instance["label"] = self._get_label(instance)

    def _update_task_attr_def(self, instance):
        """Offer the tasks of the shot, once its clip is known.

        The instances are collected before their shots, so the 'Task'
        attribute is made again for a new or another shot clip.
        """
        clip_index = instance.get("clip_index")
        if instance.transient_data.get("task_clip_index") == clip_index:
            return
        instance.transient_data["task_clip_index"] = clip_index
        instance.set_create_attr_defs(
            self.get_attr_defs_for_instance(instance)
        )

    def _add_instance(self, data, tag, sequence):
        instance = CreatedInstance(
            product_base_type=self.product_base_type,
            product_type=data.get("productType") or self.product_type,
            product_name=data["productName"],
            data=data,
            creator=self,
        )
        instance.transient_data.update(
            {
                "tag": tag,
                "sequence": sequence,
                # The shot folder may be created by this publish
                "has_promised_context": True,
            }
        )
        if data.get("clip_index") in self._shot_track_items:
            # Made with the tasks of its shot
            instance.transient_data["task_clip_index"] = data["clip_index"]
        parent_id = data.get("parent_instance_id")
        if parent_id:
            instance.set_parent(parent_id, self._parent_flags())
        self._add_instance_to_context(instance)
        return instance

    def _store_instance(self, instance):
        tag = instance.transient_data.get("tag")
        if tag is None:
            return
        tag_data = tags.get_tag_data(tag, legacy=True)
        tag_data[_INSTANCE_KEY] = instance.data_to_store()
        tags.update_tag(tag, {"metadata": tag_data})

    def _get_frame_product_name(self, variant):
        # No folder and task entity: the shot may be created by the publish
        try:
            return super().get_product_name(
                self.create_context.get_current_project_name(),
                None,
                None,
                variant,
            )
        except (TaskNotSetError, TemplateFillError):
            # The template of the project needs the task or the folder
            product_name = f"{self.product_type}{variant[:1].upper()}"
            product_name += variant[1:]
            self.log.warning(
                "Product name template needs a task or a folder, which a"
                f" frame reference has not, '{product_name}' is used."
            )
            return product_name

    @staticmethod
    def _get_label(data):
        return f"{data['folderPath']} {data['productName']}"

    @staticmethod
    def _parent_flags():
        # Disabled with its shot, removed with its shot
        return ParentFlags.share_active | ParentFlags.parent_lifetime


class CreateFrameReferenceAtPlayhead(Creator):
    """'Frame Reference' of the frame under the playhead.

    Tags the frame of the current sequence under the viewer's playhead,
    and 'CreateFrameReference' makes and owns its instance, as for a tag
    dropped by the user.
    """

    settings_category = "hiero"
    # Enabled and disabled with 'CreateFrameReference'
    settings_name = "CreateFrameReference"

    identifier = "io.ayon.creators.hiero.frame_reference.playhead"
    label = "Frame Reference"
    product_base_type = "image"
    product_type = product_base_type
    icon = MaterialSymbolsIcon("image")
    description = "Image product of the shot frame under the playhead"
    detailed_description = HOW_TO

    default_variant = DEFAULT_VARIANT
    default_variants = [DEFAULT_VARIANT]
    create_allow_context_change = False

    def get_pre_create_attr_defs(self):
        # How the frame workflow works, in place of 'no options'
        return [UILabelDef(WORKFLOW)]

    def get_product_name(
        self,
        project_name,
        folder_entity,
        task_entity,
        variant,
        host_name=None,
        instance=None,
        project_entity=None,
        product_type=None,
    ):
        """Product name of the frame under the playhead, for the preview
        of the publisher."""
        frame_creator = self._get_frame_creator()
        sequence = lib.get_current_sequence()
        if frame_creator is None or sequence is None:
            return super().get_product_name(
                project_name,
                folder_entity,
                task_entity,
                get_frame_variant(variant, ""),
                host_name=host_name,
                instance=instance,
                project_entity=project_entity,
                product_type=product_type,
            )
        frame = get_playhead_frame(sequence)
        shot = None
        if frame is not None:
            shot = find_shot(frame, frame_creator._get_shots())
        shot_frame = ""
        if shot is not None:
            shot_frame = get_shot_frame(frame, *shot)
        return frame_creator._get_frame_product_name(
            get_frame_variant(variant, shot_frame)
        )

    def create(self, product_name, instance_data, pre_create_data):
        frame_creator = self._get_frame_creator()
        if frame_creator is None:
            raise CreatorError("The 'Frame Reference' creator is disabled.")
        sequence = lib.get_current_sequence()
        if sequence is None:
            raise CreatorError("Open a sequence in the timeline first.")
        frame = get_playhead_frame(sequence)
        if frame is None:
            raise CreatorError(
                f"Show '{sequence.name()}' in the viewer and move its"
                " playhead to the frame."
            )
        frame_creator.create_at_frame(
            sequence, frame, instance_data.get("variant")
        )

    def collect_instances(self):
        # The instances are 'CreateFrameReference' ones
        pass

    def update_instances(self, update_list):
        pass

    def remove_instances(self, instances):
        pass

    def _get_frame_creator(self):
        return self.create_context.creators.get(FRAME_REFERENCE_CREATOR_ID)
