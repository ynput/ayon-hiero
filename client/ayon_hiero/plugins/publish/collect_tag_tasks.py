from pyblish import api

from ayon_hiero.api import tags


class CollectClipTagTasks(api.InstancePlugin):
    """Collect Tags from selected track items."""

    order = api.CollectorOrder - 0.077
    label = "Collect Tag Tasks"
    hosts = ["hiero"]
    families = ["shot"]

    def process(self, instance):
        instance.data["tasks"] = tags.get_tasks_from_tags(
            instance.data["tags"]
        )

        self.log.info("Collected Tasks from Tags: `{}`".format(
            instance.data["tasks"]))
