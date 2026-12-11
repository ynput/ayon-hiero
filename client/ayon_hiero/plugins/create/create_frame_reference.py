"""Image products of the 'Frame Reference' tags on the timeline."""

from ayon_core.lib import MaterialSymbolsIcon
from ayon_core.pipeline.create import (
    AutoCreator,
    CreatedInstance,
    ParentFlags,
    TaskNotSetError,
    TemplateFillError,
)

from ayon_hiero.api import lib, tags

SHOT_CREATOR_ID = "io.ayon.creators.hiero.shot"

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

    A 'Frame Reference' tag dropped on a frame of the timeline, above a
    clip created as a shot, publishes that frame of the clip as an image
    product of the shot, one product per tag ('imageFrame1012').

    The instances are made and kept up to date on each publisher refresh
    and when shots are created, so the user only enables or disables them.
    Each one is a child of its shot and keeps its data in its tag: removing
    the instance removes the tag from the timeline. A tag that is not above
    a shot clip makes no instance.
    """

    settings_category = "hiero"

    identifier = "io.ayon.creators.hiero.frame_reference"
    label = "Frame Reference"
    product_base_type = "image"
    product_type = product_base_type
    icon = MaterialSymbolsIcon("image")

    variant_prefix = "frame"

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
        """Follow a shot whose start frame or folder changes."""
        for item in event["changes"]:
            instance = item["instance"]
            if (
                instance is None
                or instance.creator_identifier != SHOT_CREATOR_ID
            ):
                continue
            changes = item["changes"]
            if "folderPath" in changes or "workfileFrameStart" in (
                changes.get("creator_attributes") or {}
            ):
                self.create()
                return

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

        shots = []
        instances_by_id = {}
        for instance in self.create_context.instances:
            if instance.creator_identifier == self.identifier:
                instances_by_id[instance.id] = instance
            elif instance.creator_identifier == SHOT_CREATOR_ID:
                track_item = instance.transient_data.get("track_item")
                if track_item is not None:
                    shots.append((instance, track_item))

        anchored = set()
        for tag in get_frame_reference_tags(sequence):
            tag_data = tags.get_tag_data(tag, legacy=True)
            frame = int(tag.inTime())
            shot = find_shot(frame, shots)

            stored = tags.get_tag_data(tag).get(_INSTANCE_KEY) or {}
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

        # Tags removed from the timeline
        for instance_id, instance in instances_by_id.items():
            if instance_id not in anchored:
                self._remove_instance_from_context(instance)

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

    def _get_anchor_data(self, frame, tag_data, shot_instance, track_item):
        shot_frame = get_shot_frame(frame, shot_instance, track_item)
        return {
            "folderPath": shot_instance["folderPath"],
            "parent_instance_id": shot_instance.id,
            "clip_index": track_item.guid(),
            "sequenceFrame": frame,
            "shotFrame": shot_frame,
            "format": tag_data.get("format") or "png",
            "autoVariant": f"{self.variant_prefix}{shot_frame}",
        }

    def _new_instance(self, anchor, tag, sequence):
        variant = anchor["autoVariant"]
        data = dict(anchor)
        data.update(
            {
                "task": None,
                "variant": variant,
                "productName": self._get_frame_product_name(variant),
                "newHierarchyIntegration": True,
            }
        )
        data["label"] = self._get_label(data)
        return self._add_instance(data, tag, sequence)

    def _update_anchor(self, instance, anchor):
        """Follow the tag and its shot.

        A variant changed by the user is kept.

        Returns:
            bool: Anything changed.
        """
        changed = False
        for key in _ANCHOR_KEYS:
            if instance.get(key) != anchor[key]:
                instance[key] = anchor[key]
                changed = True

        auto_variant = anchor["autoVariant"]
        if instance.get("autoVariant") != auto_variant:
            if instance["variant"] == instance.get("autoVariant"):
                instance["variant"] = auto_variant
            instance["autoVariant"] = auto_variant
            changed = True

        if changed:
            instance["productName"] = self._get_frame_product_name(
                instance["variant"]
            )
            instance["label"] = self._get_label(instance)
            if instance.parent_instance_id != anchor["parent_instance_id"]:
                instance.set_parent(
                    anchor["parent_instance_id"], self._parent_flags()
                )
        return changed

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
            return self.get_product_name(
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
