"""Task of the clip products: plate, audio and the effects of a plate.

A clip product is published to a task of its shot or, without a task, to
the shot folder only. The tasks it can use are the task tags dropped on
the shot's clip, which are created with the shot when it is published,
and the tasks the shot folder already has on the server.

The default task comes from the 'task_assignment' settings of
'CreateShotClip': the profile that matches the product best (AYON
profile filtering, 'filter_profiles') picks the first of its task names,
then of its task types, that the shot has. Other profiles are not tried
when the shot has none of its tasks.
"""

import ayon_api

from ayon_core.lib import Logger, filter_profiles

# Value of the 'task' creator attribute for publishing without a task
NO_TASK = ""
NO_TASK_LABEL = "< No task >"

log = Logger.get_logger(__name__)


def merge_tasks(tag_tasks, existing_tasks):
    """Tasks of a shot: its task tags, then its tasks on the server.

    Args:
        tag_tasks (dict[str, dict]): Tasks of the shot clip's task tags.
        existing_tasks (dict[str, dict]): Tasks of the shot folder on the
            server.

    Returns:
        dict[str, dict]: Task data ('{"type": ...}') by task name. A task
            in both keeps the type of the server task.
    """
    tasks = {}
    for task_name, task_data in tag_tasks.items():
        tasks[task_name] = existing_tasks.get(task_name, task_data)
    for task_name, task_data in existing_tasks.items():
        tasks.setdefault(task_name, task_data)
    return tasks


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


def get_default_task(
    tasks,
    task_assignment,
    product_base_type,
    product_type,
    variant,
    logger=None,
):
    """Task a new clip product is assigned to by the settings.

    Args:
        tasks (dict[str, dict]): Tasks of the shot by name, in priority
            order for task types (task tags first).
        task_assignment (dict): 'task_assignment' settings of
            'CreateShotClip'.
        product_base_type (str): 'plate' or 'audio'.
        product_type (str): Product type of the product.
        variant (str): Variant of the product.
        logger (Optional[logging.Logger]): Logger of the profile filter.

    Returns:
        str: Task name, 'NO_TASK' when the feature is disabled, no profile
            matches or the shot has none of the profile's tasks.
    """
    if not tasks or not task_assignment:
        return NO_TASK
    if not task_assignment.get("enabled"):
        return NO_TASK

    profile = filter_profiles(
        task_assignment.get("profiles") or [],
        {
            "product_base_types": product_base_type,
            "product_types": product_type,
            "variants": variant,
        },
        logger=logger or log,
    )
    if not profile:
        return NO_TASK

    task_names_by_lower = {name.lower(): name for name in tasks}
    for task_name in profile.get("task_names") or []:
        task_name = task_names_by_lower.get(task_name.strip().lower())
        if task_name:
            return task_name

    for task_type in profile.get("task_types") or []:
        task_type = task_type.lower()
        for task_name, task_data in tasks.items():
            if (task_data.get("type") or "").lower() == task_type:
                return task_name
    return NO_TASK


class ExistingTasksCache:
    """Tasks of the shot folders on the server, by folder path.

    Filled with one query for all folder paths that are not cached yet.
    A shot that is not on the server yet has no tasks.
    """

    def __init__(self):
        self._tasks_by_path = {}

    def clear(self):
        self._tasks_by_path.clear()

    def prefetch(self, project_name, folder_paths):
        """Query the tasks of the folder paths that are not cached."""
        missing = {
            folder_path
            for folder_path in folder_paths
            if folder_path
            and (project_name, folder_path) not in self._tasks_by_path
        }
        if not project_name or not missing:
            return

        for folder_path in missing:
            self._tasks_by_path[(project_name, folder_path)] = {}

        try:
            tasks_by_path = ayon_api.get_tasks_by_folder_paths(
                project_name,
                list(missing),
                fields={"name", "taskType"},
            )
        except Exception:
            log.warning(
                "Could not get the tasks of the shots from the server.",
                exc_info=True,
            )
            return

        for folder_path, task_entities in tasks_by_path.items():
            self._tasks_by_path[(project_name, folder_path)] = {
                task_entity["name"]: {"type": task_entity["taskType"]}
                for task_entity in task_entities or []
            }

    def get(self, project_name, folder_path):
        """Tasks of a folder on the server.

        Returns:
            dict[str, dict[str, str]]: Task data ('{"type": ...}') by name.
        """
        self.prefetch(project_name, [folder_path])
        return dict(self._tasks_by_path.get((project_name, folder_path), {}))
