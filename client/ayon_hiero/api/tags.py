from typing import Optional

import ast
import json
import re
import hiero

import ayon_api

from ayon_core.lib import Logger
from ayon_core.pipeline import get_current_project_name

from . import constants


log = Logger.get_logger(__name__)

# Tag metadata key where AYON data are stored as json string
_JSON_METADATA_KEY = "tag.json_metadata"
# Metadata keys set by Hiero itself on each tag
_HIERO_TAG_KEYS = {"applieswhole", "note", "label"}

# Tag of the project tags that publishes a frame of the timeline
FRAME_REFERENCE_TAG_NAME = "Frame Reference"
# Former names of the project tags, renamed when the tags are updated
_LEGACY_TAG_NAMES = {FRAME_REFERENCE_TAG_NAME: "FrameMain"}


def tag_data():
    return {
        "[Lenses]": {
            "Set lense here": {
                "editable": "1",
                "note": "Adjust parameters of your lense and then drop to clip. Remember! You can always overwrite on clip",  # noqa
                "icon": "lense.png",
                "metadata": {
                    "focalLengthMm": 57

                }
            }
        },
        # "NukeScript": {
        #     "editable": "1",
        #     "note": "Collecting track items to Nuke scripts.",
        #     "icon": "icons:TagNuke.png",
        #     "metadata": {
        #         "productType": "nukescript",
        #         "productName": "main"
        #     }
        # },
        "Comment": {
            "editable": "1",
            "note": "Comment on a shot.",
            "icon": "icons:TagComment.png",
            "metadata": {
                "productType": "comment",
                "productName": "main"
            }
        },
        FRAME_REFERENCE_TAG_NAME: {
            "editable": "1",
            "note": (
                "Drop on the viewer over a shot clip and pick 'Tag this"
                " frame' to publish the frame as an image product of the"
                " shot. The 'Frame Reference' creator of the publisher"
                " tags the frame under the playhead."
            ),
            "icon": "z_layer_main.png",
            "metadata": {
                "productType": "frame",
                "format": "png"
            }
        }
    }


def add_frame_reference_tag(sequence, frame):
    """Tag a frame of the sequence with a 'Frame Reference' tag.

    Args:
        sequence (hiero.core.Sequence): Sequence to tag.
        frame (int): Frame of the sequence.

    Returns:
        hiero.core.Tag: The tag on the sequence.
    """
    tag = create_tag(
        FRAME_REFERENCE_TAG_NAME, tag_data()[FRAME_REFERENCE_TAG_NAME]
    )
    sequence.addTagToRange(tag, frame, frame)
    # The sequence holds a copy of the tag
    return next(
        tag
        for tag in reversed(sequence.tags())
        if int(tag.inTime()) == frame and is_frame_reference_tag(tag)
    )


def is_frame_reference_tag(tag):
    """Whether a tag publishes a frame of the timeline.

    'Frame Reference' tags and the older 'FrameMain' tags (also OpenPype
    ones) are recognized by their product type, whatever their name.

    Args:
        tag (hiero.core.Tag): Tag of a sequence.

    Returns:
        bool: The tag publishes a frame.
    """
    data = get_tag_data(tag, legacy=True)
    product_type = (
        data.get("productBaseType")
        or data.get("productType")
        or data.get("family")
    )
    return product_type == "frame"


def create_tag(key, data):
    """
    Creating Tag object.

    Args:
        key (str): name of tag
        data (dict): parameters of tag

    Returns:
        object: Tag object
    """
    tag = hiero.core.Tag(str(key))
    return update_tag(tag, data)


def update_tag(tag, data):
    """
    Fixing Tag object.

    Args:
        tag (obj): Tag object
        data (dict): parameters of tag
    """
    # set icon if any available in input data
    if data.get("icon"):
        tag.setIcon(str(data["icon"]))

    # get metadata of tag
    mtd = tag.metadata()
    # get metadata key from data
    data_mtd = data.get("metadata", {})

    mtd.setValue(
        _JSON_METADATA_KEY,
        json.dumps(data_mtd)
    )
    # set note description of tag
    if "note" in data:
        tag.setNote(str(data["note"]))

    return tag


def get_tag_data(tag, legacy=False):
    """
    Args:
        tag (hiero.core.Tag): The tag to retrieve data from.
        legacy (bool): Fallback to legacy (OpenPype) tag metadata when
            the tag has no AYON data.

    Returns:
        dict. The tag data.
    """
    metadata = tag.metadata()
    if not metadata.hasKey(_JSON_METADATA_KEY):
        return get_legacy_tag_data(tag) if legacy else {}

    try:
        return json.loads(metadata.value(_JSON_METADATA_KEY))

    except json.JSONDecodeError:
        return {}


def get_legacy_tag_data(tag):
    """Get data of legacy (OpenPype) tag.

    The data used to be stored as separate 'tag.<key>' metadata with
    stringified values, AYON stores all data as single json string instead.
    This is only used to read data of tags created before that change.

    Args:
        tag (hiero.core.Tag): The tag to retrieve data from.

    Returns:
        dict. The tag data.
    """
    data = {}
    for key, value in tag.metadata().dict().items():
        key = key.replace("tag.", "")
        if key in _HIERO_TAG_KEYS:
            continue

        # convert stringified values to correct types
        try:
            # capture exceptions which are related to strings only
            if re.match(r"^[\d]+$", value):
                value = int(value)
            elif value == "True":
                value = True
            elif value == "False":
                value = False
            elif value == "None":
                value = None
            elif not re.match(r"^[\w\d_]+$", value):
                value = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            pass

        data[key] = value

    return data


def get_task_from_tag(tag):
    """Task name and type of a task tag.

    Task tags come from the '[Tasks]' bin of the project tags, one tag
    per project task type. The tag label is the task name, so a user can
    rename a dropped tag to name the task.

    Args:
        tag (hiero.core.Tag): Tag of a track item.

    Returns:
        Optional[tuple[str, str]]: Task name and task type, None when
            the tag is not a task tag.
    """
    metadata = dict(tag.metadata())
    task_name = metadata.get("tag.label") or tag.name()
    json_metadata = metadata.get(_JSON_METADATA_KEY)
    if json_metadata:
        try:
            data = json.loads(json_metadata)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        # NOTE 'productBaseType' was added after 'json_metadata'
        product_base_type = (
            data.get("productBaseType") or data.get("productType")
        )
        if product_base_type != "task":
            return None
        return task_name, data.get("type")

    # Backward compatibility for older tags
    product_type = metadata.get("tag.productType")
    if product_type is None:
        product_type = metadata.get("tag.family", "")
    if "task" not in product_type:
        return None
    return task_name, metadata.get("tag.type", "")


def get_tasks_from_tags(tags):
    """Tasks of the task tags, in the order of the tags.

    Args:
        tags (Iterable[hiero.core.Tag]): Tags of a track item.

    Returns:
        dict[str, dict[str, str]]: Task type by task name,
            '{"compositing": {"type": "Compositing"}}'.
    """
    tasks = {}
    for tag in tags or []:
        task = get_task_from_tag(tag)
        if task:
            task_name, task_type = task
            tasks[task_name] = {"type": task_type}
    return tasks


def get_workfile_bin(
        create: bool = False,
    ) -> Optional[hiero.core.Tag]:
    from .lib import get_current_project  # noqa prevent-circular-import
    current_project = get_current_project()

    # retrieve parent tag bin
    project_tag_bin = current_project.tagsBin()
    for tag_bin in project_tag_bin.bins():
        if tag_bin.name() == constants.AYON_WORKFILE_TAG_BIN:
            break
    else:
        if create:
            tag_bin = project_tag_bin.addItem(constants.AYON_WORKFILE_TAG_BIN)
        else:
            return None

    # retrieve tag
    return tag_bin


def get_or_create_workfile_tag(
    tag_name: str, create: bool = False
) -> Optional[hiero.core.Tag]:
    """
    Args:
        tag_name (str): The name of the tag to create.
        create (bool): Create the project tag if missing.

    Returns:
        hiero.core.Tag: The AYON tag or None

    """
    tag_bin = get_workfile_bin(create=create)
    if not tag_bin:
        return None

    for item in tag_bin.items():
        if (isinstance(item, hiero.core.Tag)
            and item.name() == tag_name):
            return item

    if not create:
        return None

    workfile_tag = hiero.core.Tag(tag_name)
    tag_bin.addItem(workfile_tag)
    return workfile_tag


def remove_workfile_tag(tag_name: str) -> None:
    """Remove tag from AYON workfile tag bin.

    Args:
        tag_name (str): The name of the tag to create.

    """
    from .lib import get_current_project  # noqa prevent-circular-import
    current_project = get_current_project()

    project_tag_bin = current_project.tagsBin()
    for tag_bin in project_tag_bin.bins():
        if tag_bin.name() != constants.AYON_WORKFILE_TAG_BIN:
            continue

        for item in tag_bin.items():
            if (
                isinstance(item, hiero.core.Tag)
                and item.name() == tag_name
            ):
                tag_bin.removeItem(item)
                return
        break


def add_tags_to_workfile():
    """
    Will create default tags from presets.
    """
    from .lib import get_current_project

    def add_tag_to_bin(root_bin, name, data):
        # for Tags to be created in root level Bin
        # at first check if any of input data tag is not already created
        done_tag = next((t for t in root_bin.items()
                        if str(name) in t.name()), None)
        legacy_name = _LEGACY_TAG_NAMES.get(name)
        if not done_tag and legacy_name:
            # Rename the tag of an older workfile
            done_tag = next((t for t in root_bin.items()
                            if t.name() == legacy_name), None)

        if not done_tag:
            # create Tag
            tag = create_tag(name, data)
            tag.setName(str(name))

            log.debug("__ creating tag: {}".format(tag))
            # adding Tag to Root Bin
            root_bin.addItem(tag)
        else:
            # update only non hierarchy tags
            update_tag(done_tag, data)
            done_tag.setName(str(name))
            log.debug("__ updating tag: {}".format(done_tag))

    # get project and root bin object
    project = get_current_project()
    root_bin = project.tagsBin()

    if "Tag Presets" in project.name():
        return

    log.debug("Setting default tags on project: {}".format(project.name()))

    # get hiero tags.json
    nks_pres_tags = tag_data()

    # Get project task types.
    project_name = get_current_project_name()
    project_entity = ayon_api.get_project(project_name)
    task_types = project_entity["taskTypes"]
    nks_pres_tags["[Tasks]"] = {}
    log.debug("__ tasks: {}".format(task_types))
    for task_type in task_types:
        task_type_name = task_type["name"]
        nks_pres_tags["[Tasks]"][task_type_name.lower()] = {
            "editable": "1",
            "note": task_type_name,
            "icon": "icons:TagGood.png",
            "metadata": {
                "productType": "task",
                "type": task_type_name
            }
        }

    # loop through tag data dict and create deep tag structure
    for _k, _val in nks_pres_tags.items():
        # check if key is not decorated with [] so it is defined as bin
        bin_find = None
        pattern = re.compile(r"\[(.*)\]")
        _bin_finds = pattern.findall(_k)
        # if there is available any then pop it to string
        if _bin_finds:
            bin_find = _bin_finds.pop()

        # if bin was found then create or update
        if bin_find:
            root_add = False
            # first check if in root lever is not already created bins
            bins = [b for b in root_bin.items()
                    if b.name() in str(bin_find)]

            if bins:
                bin = bins.pop()
            else:
                root_add = True
                # create Bin object for processing
                bin = hiero.core.Bin(str(bin_find))

            # update or create tags in the bin
            for __k, __v in _val.items():
                add_tag_to_bin(bin, __k, __v)

            # finally add the Bin object to the root level Bin
            if root_add:
                # adding Tag to Root Bin
                root_bin.addItem(bin)
        else:
            add_tag_to_bin(root_bin, _k, _val)

    log.info("Default Tags were set...")
