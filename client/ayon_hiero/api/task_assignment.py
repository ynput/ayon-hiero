"""Task of the clip products: plate, audio, the effects of a plate and
the frame references of a shot.

A clip product is published to a task of its shot or, without a task, to
the shot folder only. The tasks it can use are the task tags dropped on
the shot's clip, which are created with the shot when it is published.

The default task comes from the 'task_assignment' settings of
'CreateShotClip': the first task tag whose name matches the 'default_task'
pattern of the product base type. It is set once, when the product is
created, so a task the user picks is never changed afterwards.
"""

import re

from ayon_core.lib import Logger

# Value of the 'task' creator attribute for publishing without a task
NO_TASK = ""
NO_TASK_LABEL = "< No task >"

log = Logger.get_logger(__name__)


def get_task_enum_items(tasks, current_task=None):
    """Items of the 'task' creator attribute.

    Args:
        tasks (dict[str, dict]): Tasks of the shot by name.
        current_task (Optional[str]): Task stored on the instance. It is
            kept as an item when the shot does not have it anymore, so the
            value is not lost and the publish validation reports it.

    Returns:
        list[dict[str, str]]: Enum items, 'no task' first.
    """
    items = [{"value": NO_TASK, "label": NO_TASK_LABEL}]
    for task_name in sorted(tasks, key=lambda name: name.lower()):
        task_type = tasks[task_name].get("type")
        label = task_name
        if task_type:
            label = f"{task_name} ({task_type})"
        items.append({"value": task_name, "label": label})

    if current_task and current_task not in tasks:
        items.append(
            {
                "value": current_task,
                "label": f"{current_task} (not on the shot)",
            }
        )
    return items


def get_default_task(tasks, task_assignment, product_base_type):
    """Task preselected for a product by the 'task_assignment' settings.

    Args:
        tasks (Iterable[str]): Task names of the shot, in the order of its
            task tags.
        task_assignment (Optional[dict]): 'task_assignment' settings of
            'CreateShotClip'.
        product_base_type (str): Product base type, e.g. 'plate'.

    Returns:
        str: The first task whose whole name matches a 'default_task'
            pattern of the product base type (regex, case-insensitive),
            NO_TASK without one or with the settings disabled.
    """
    if not task_assignment or not task_assignment.get("enabled"):
        return NO_TASK

    for item in task_assignment.get("default_tasks") or []:
        pattern = item.get("default_task")
        if not pattern or item.get("product_base_type") != product_base_type:
            continue
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            log.warning(f"Default task '{pattern}' is not a regex: {exc}")
            continue
        for task_name in tasks:
            if regex.fullmatch(task_name):
                return task_name
    return NO_TASK
