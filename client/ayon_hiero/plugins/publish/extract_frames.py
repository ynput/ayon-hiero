import math
import os

import pyblish.api

from ayon_core.lib import (
    get_oiio_tool_args,
    run_subprocess,
)
from ayon_core.pipeline import PublishError, publish

from ayon_hiero.api import lib


def get_time_warps(track_item, sequence_frame):
    """Enabled 'TimeWarp' soft effects of a clip at a frame of the sequence.

    The effects linked to the clip, or to no clip, on the clip's track.
    """
    import hiero.core

    time_warps = []
    for effect in lib.flatten(track_item.parent().subTrackItems()):
        if not isinstance(effect, hiero.core.EffectTrackItem):
            continue
        if not effect.isEnabled() or "TimeWarp" not in effect.node().Class():
            continue
        linked = effect.linkedItems()
        if linked and track_item not in linked:
            continue
        if not effect.timelineIn() <= sequence_frame <= effect.timelineOut():
            continue
        time_warps.append(effect)
    return time_warps


def get_clip_frame(track_item, sequence_frame):
    """Frame of the clip, counted from its first media frame, the viewer
    shows at a frame of the sequence.

    The 'lookup' curve of a 'TimeWarp' soft effect maps the frame of the
    sequence to the frame of the sequence the clip is read at; the clip's
    own speed is in 'mapTimelineToSource'. A frame between two is the
    lower one, as the viewer shows it.
    """
    frame = float(sequence_frame)
    for time_warp in get_time_warps(track_item, sequence_frame):
        frame = time_warp.node()["lookup"].getValueAt(frame)
    clip_frame = track_item.mapTimelineToSource(sequence_frame) + (
        (frame - sequence_frame) * track_item.playbackSpeed()
    )
    return int(math.floor(clip_frame + 1e-6))


class ExtractFrames(publish.Extractor):
    """Extract the frame of a 'Frame Reference' image product.

    The frame is read from the media of the shot's clip, at the frame of
    the sequence the tag is on, retimed by the clip's speed and its
    'TimeWarp' soft effects as the viewer shows it. The other soft effects
    are not baked, as for the plate.

    The thumbnail of the version is the clip's thumbnail of that frame, as
    the viewer shows it: it is given as 'thumbnailSource' to ayon-core's
    'ExtractThumbnailFromSource', which makes the thumbnail representation
    and the version thumbnail from it. The same image is the reviewable of
    the version on the server ('webreview', uploaded by ayon-core's
    'IntegrateAYONReview'), not published as a file of the product.
    """

    # Before ayon-core's 'ExtractThumbnailFromSource'
    order = pyblish.api.ExtractorOrder - 0.001
    label = "Extract Frames"
    hosts = ["hiero"]
    families = ["frame"]
    movie_extensions = ["mov", "mp4"]
    # Images the server previews as a reviewable
    review_extensions = ["png", "jpg", "jpeg"]

    def process(self, instance):
        staging_dir = self.staging_dir(instance)
        output_ext = instance.data["format"]
        output_file = f"{instance.data['productName']}.{output_ext}"
        output_path = os.path.join(staging_dir, output_file)

        track_item = instance.data["trackItem"]
        media_source = track_item.source().mediaSource()
        input_path = media_source.fileinfos()[0].filename()
        # Frame of the clip, counted from its first media frame
        clip_frame = get_clip_frame(track_item, instance.data["sequenceFrame"])
        input_frame = clip_frame + int(media_source.startTime())

        args = get_oiio_tool_args("oiiotool")
        ext = os.path.splitext(input_path)[1][1:].lower()
        if ext in self.movie_extensions:
            args.extend(["--subimage", str(input_frame)])
        elif not media_source.singleFile():
            args.extend(["--frames", str(input_frame)])

        if ext == "exr":
            args.extend(["--powc", "0.45,0.45,0.45,1.0"])

        args.extend([input_path, "-o", output_path])
        output = run_subprocess(args)

        failed_output = "oiiotool produced no output."
        if failed_output in output or not os.path.exists(output_path):
            raise PublishError(f"oiiotool processing failed. Args: {args}")

        self.log.info(
            f"Frame {input_frame} of '{input_path}' extracted to"
            f" '{output_path}'."
        )
        instance.data["representations"] = [
            {
                "name": output_ext,
                "ext": output_ext,
                "files": output_file,
                "stagingDir": staging_dir,
            }
        ]

        thumbnail_path = self._save_clip_thumbnail(
            track_item,
            clip_frame,
            os.path.join(
                staging_dir,
                f"{instance.data['productName']}_thumbnail_source.png",
            ),
        )
        # The image itself without a clip thumbnail, not colour managed
        instance.data["thumbnailSource"] = thumbnail_path or output_path

        review_path = thumbnail_path
        if (
            review_path is None
            and output_ext.lower() in self.review_extensions
        ):
            review_path = output_path
        if review_path is None:
            self.log.warning(
                f"No reviewable for '{output_path}': the server previews"
                f" only {', '.join(self.review_extensions)} images."
            )
            return
        review_ext = os.path.splitext(review_path)[1][1:]
        instance.data["representations"].append(
            {
                "name": "webreview",
                "ext": review_ext,
                "files": os.path.basename(review_path),
                "stagingDir": os.path.dirname(review_path),
                "outputName": "webreview",
                # Uploaded to the server, not published with the product
                "tags": ["webreview", "delete"],
            }
        )

    def _save_clip_thumbnail(self, track_item, clip_frame, path):
        """Save the clip's thumbnail of a frame, as the viewer shows it.

        Returns:
            Optional[str]: The path, None when the clip has no thumbnail.
        """
        # Hiero > 16.0 changed thumbnail default layer from "colour" to "rgb"
        for layer_name in ("rgb", "colour"):
            try:
                qimage = track_item.thumbnail(clip_frame, layer_name)
                break
            except RuntimeError:
                continue
        else:
            qimage = None

        if qimage is None or qimage.isNull() or not qimage.save(path, "png"):
            self.log.warning(
                f"No thumbnail of frame {clip_frame} of '{track_item.name()}',"
                " the thumbnail is made from the extracted image."
            )
            return None
        return path
