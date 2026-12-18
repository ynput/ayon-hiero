import inspect

import pyblish.api

from ayon_core.pipeline.publish import (
    PublishValidationError,
    ValidateContentsOrder,
)


class ValidateClipTask(pyblish.api.InstancePlugin):
    """Validate the task of a plate, audio, effect or frame is a shot task.

    The task is picked in the creator from the task tags on the shot's
    clip. The task tag may have been removed from the clip since; a task
    the shot already has on the server is fine without its tag.
    """

    order = ValidateContentsOrder
    hosts = ["hiero"]
    families = ["plate", "audio", "effect", "frame"]
    label = "Validate Clip Task"

    def process(self, instance):
        task_name = instance.data.get("task")
        if not task_name:
            return

        # The shot already has the task on the server
        if instance.data.get("taskEntity"):
            return

        shot_tasks = self._get_shot_tasks(instance)
        if task_name in shot_tasks:
            return

        folder_path = instance.data.get("folderPath")
        raise PublishValidationError(
            f"Task '{task_name}' of '{instance.data['label']}' is not"
            f" a task of the shot '{folder_path}'.",
            title="Task is not on the shot",
            description=self._get_description(
                task_name, folder_path, sorted(shot_tasks)
            ),
        )

    def _get_shot_tasks(self, instance):
        """Tasks of the shot's task tags ('CollectClipTagTasks')."""
        parent_id = instance.data.get("parent_instance_id")
        for other in instance.context:
            if other.data.get("instance_id") == parent_id:
                return other.data.get("tasks") or {}
        return {}

    @staticmethod
    def _get_description(task_name, folder_path, shot_tasks):
        tasks_text = ", ".join(f"`{name}`" for name in shot_tasks)
        if not tasks_text:
            tasks_text = "none"
        return inspect.cleandoc(f"""
            ### Task is not on the shot

            The product is set to the task `{task_name}`, which the shot
            `{folder_path}` does not have: it is not one of the task tags
            on the shot's clip, and the shot does not have it on the
            server.

            Tasks of the shot's task tags: {tasks_text}.

            ### How to repair?

            - Drop the task tag back on the shot's clip, or
            - pick another task, or `< No task >`, in the product's
              **Task** attribute and publish again.
        """)
