import ayon_api
import pyblish.api
from ayon_core.pipeline.template_data import get_task_template_data


class ExtractClipTaskEntity(pyblish.api.ContextPlugin):
    """Task entity of clip products whose task was created by this publish.

    'ExtractHierarchyToAYON' creates the tasks of the task tags on the shots,
    but fills the task entity only of instances without a folder entity.
    A plate, audio, effect or frame of a shot that already exists, sent to a
    task new on that shot, would be integrated without its task.
    """

    order = pyblish.api.ExtractorOrder - 0.005
    label = "Clip Task Entity"

    product_base_types = {"plate", "audio", "effect", "image"}

    def process(self, context):
        instances = [
            instance
            for instance in context
            if instance.data.get("publish") is not False
            and instance.data.get("productBaseType")
            in self.product_base_types
            and instance.data.get("task")
            and not instance.data.get("taskEntity")
            and instance.data.get("folderEntity")
        ]
        if not instances:
            return

        project_name = context.data["projectName"]
        project_entity = context.data["projectEntity"]
        folder_ids = {
            instance.data["folderEntity"]["id"] for instance in instances
        }
        # Same match as 'ExtractHierarchyToAYON' uses to create the tasks
        task_entities = {
            (task_entity["folderId"], task_entity["name"].lower()): task_entity
            for task_entity in ayon_api.get_tasks(
                project_name, folder_ids=folder_ids
            )
        }

        for instance in instances:
            folder_entity = instance.data["folderEntity"]
            task_name = instance.data["task"]
            task_entity = task_entities.get(
                (folder_entity["id"], task_name.lower())
            )
            if task_entity is None:
                self.log.warning(
                    f"Task '{task_name}' not found on"
                    f" '{folder_entity['path']}', {instance} is published"
                    " without a task."
                )
                continue

            instance.data["taskEntity"] = task_entity
            instance.data["anatomyData"].update(
                get_task_template_data(project_entity, task_entity)
            )
            self.log.debug(
                f"{instance} is published to the task"
                f" '{task_entity['name']}' of '{folder_entity['path']}'."
            )
