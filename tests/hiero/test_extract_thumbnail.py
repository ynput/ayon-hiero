"""`ExtractThumbnail` publish plugin in a real Hiero session."""

import subprocess

import pyblish.api
from conftest import load_publish_plugin

from ayon_core.lib import StringTemplate

# ayon-core's default publish file template
PUBLISH_FILE = (
    "{project[code]}_{folder[name]}_{product[name]}_v{version:0>3}"
    "<_{output}><.{frame:0>4}><_{udim}>.{ext}"
)


def _publish_file(representation):
    data = {
        "project": {"code": "test"},
        "folder": {"name": "sh010"},
        "product": {"name": "plateMain"},
        "version": 1,
        "ext": representation["ext"],
    }
    if representation.get("outputName"):
        data["output"] = representation["outputName"]
    return StringTemplate.format_strict_template(PUBLISH_FILE, data)


def test_thumbnail_of_still_png_plate(make_shot, oiiotool, tmp_path):
    """A single PNG plate and its thumbnail don't share a publish file."""
    still = tmp_path / "still.png"
    subprocess.run(
        [oiiotool, "--pattern", "constant:color=0.5,0.25,0.1", "320x180",
         "3", "-o", str(still)],
        check=True,
        capture_output=True,
    )
    track_item = make_shot(source_in=0, source_out=0, media=str(still))

    context = pyblish.api.Context()
    instance = context.create_instance("plateMain")
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()
    instance.data.update(
        {
            "trackItem": track_item,
            "stagingDir": str(staging_dir),
            "representations": [
                {"name": "png", "ext": "png", "files": still.name}
            ],
        }
    )
    plugin = load_publish_plugin("extract_thumbnail.py", "ExtractThumbnail")
    plugin().process(instance)

    plate, thumbnail = instance.data["representations"]
    assert thumbnail["name"] == "thumbnail"
    assert _publish_file(plate) != _publish_file(thumbnail)
