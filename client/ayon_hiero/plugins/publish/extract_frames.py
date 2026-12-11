import os
import pyblish.api

from ayon_core.lib import (
    get_oiio_tool_args,
    run_subprocess,
)
from ayon_core.pipeline import PublishError, publish


class ExtractFrames(publish.Extractor):
    """Extract the frame of a 'Frame Reference' image product.

    The frame is read from the media of the shot's clip, at the frame of
    the sequence the tag is on.
    """

    order = pyblish.api.ExtractorOrder
    label = "Extract Frames"
    hosts = ["hiero"]
    families = ["frame"]
    movie_extensions = ["mov", "mp4"]

    def process(self, instance):
        staging_dir = self.staging_dir(instance)
        output_ext = instance.data["format"]
        output_file = f"{instance.data['productName']}.{output_ext}"
        output_path = os.path.join(staging_dir, output_file)

        track_item = instance.data["trackItem"]
        media_source = track_item.source().mediaSource()
        input_path = media_source.fileinfos()[0].filename()
        input_frame = int(
            track_item.mapTimelineToSource(instance.data["sequenceFrame"])
            + media_source.startTime()
        )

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
