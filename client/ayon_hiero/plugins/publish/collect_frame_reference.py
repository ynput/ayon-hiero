import pyblish.api

from ayon_core.pipeline import PublishError

FRAME_REFERENCE_CREATOR_ID = "io.ayon.creators.hiero.frame_reference"
PLATE_CREATOR_ID = "io.ayon.creators.hiero.plate"


class CollectFrameReference(pyblish.api.InstancePlugin):
    """Clip, frame and task of a 'Frame Reference' image product.

    The image is the frame of the shot's clip under the tag, published to
    the shot with the task picked on the frame. Frames made before they had
    a task of their own take the task of the plate of that clip.
    """

    order = pyblish.api.CollectorOrder - 0.47
    label = "Collect Frame Reference"
    hosts = ["hiero"]
    families = ["image"]

    SHOT_KEYS = (
        "folderPath",
        "fps",
        "resolutionWidth",
        "resolutionHeight",
        "pixelAspect",
    )

    def process(self, instance):
        if (
            instance.data.get("creator_identifier")
            != FRAME_REFERENCE_CREATOR_ID
        ):
            return

        # Mark for 'ExtractFrames'
        instance.data["families"].append("frame")
        context = instance.context

        edit_shared_data = context.data.get("editorialSharedData", {})
        shot_data = edit_shared_data.get(instance.data["parent_instance_id"])
        if shot_data is None:
            raise PublishError(
                f"Could not find shot instance for {instance.data['label']}."
                " Please ensure it is set and enabled."
            )
        instance.data.update(
            {key: shot_data[key] for key in self.SHOT_KEYS if key in shot_data}
        )

        clip_index = instance.data["clip_index"]
        track_item = self._get_track_item(context, clip_index)
        if track_item is None:
            raise PublishError(
                f"Could not find the clip of {instance.data['label']}"
                " on the timeline."
            )
        instance.data["trackItem"] = track_item

        frame = instance.data["shotFrame"]
        instance.data.update(
            {
                "frameStart": frame,
                "frameEnd": frame,
                "handleStart": 0,
                "handleEnd": 0,
            }
        )

        creator_attributes = instance.data.get("creator_attributes") or {}
        if "task" in creator_attributes:
            # Empty for the shot folder only
            instance.data["task"] = creator_attributes["task"] or None
        else:
            # Made before the frames had a task of their own
            instance.data["task"] = self._get_plate_task(context, clip_index)
        self.log.debug(
            f"{instance} is frame {instance.data['sequenceFrame']} of the"
            f" sequence, {frame} of the shot, task:"
            f" {instance.data['task']}."
        )

    @staticmethod
    def _get_track_item(context, clip_index):
        for video_track in context.data["activeTimeline"].videoTracks():
            for item in video_track.items():
                if item.guid() == clip_index:
                    return item
        return None

    @staticmethod
    def _get_plate_task(context, clip_index):
        """Task of the plate of the shot clip, None for the shot folder."""
        for other in context:
            if (
                other.data.get("productBaseType") == "plate"
                and other.data.get("clip_index") == clip_index
            ):
                # 'CollectPlate' has set it
                return other.data.get("task")

        # The plate is not published, take the task it has in the publisher
        create_context = context.data.get("create_context")
        if create_context is None:
            return None
        for created in create_context.instances:
            if (
                created.creator_identifier == PLATE_CREATOR_ID
                and created.get("clip_index") == clip_index
            ):
                return created["creator_attributes"].get("task") or None
        return None
