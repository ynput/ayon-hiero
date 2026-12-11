from ayon_server.settings import BaseSettingsModel, SettingsField


def item_type_enum_resolver():
    return [
        {"value": "action", "label": "Action"},
        {"value": "menu", "label": "Menu"},
        {"value": "separator", "label": "Separator"},
    ]


def menu_item_type_enum_resolver():
    return [
        {"value": "action", "label": "Action"},
        {"value": "separator", "label": "Separator"},
    ]


def source_type_enum_resolver():
    return [
        {"value": "python", "label": "Python"},
        {"value": "file", "label": "Python file (set filepath as command)"},
    ]


class ActionModel(BaseSettingsModel):
    """Action Definition"""
    title: str = SettingsField("", title="Title")
    tooltip: str = SettingsField("", title="Tooltip")
    source_type: str = SettingsField(
        "file",
        title="Source Type",
        enum_resolver=source_type_enum_resolver,
        conditional_enum=True,
    )
    python: str = SettingsField(
        "",
        title="Python",
        widget="textarea",
        syntax="python",
    )
    file: str = SettingsField("", title="Filepath")


class MenuItemDefinition(BaseSettingsModel):
    """Item Definition"""
    _layout = "expanded"

    item_type: str = SettingsField(
        "action",
        title="Type",
        enum_resolver=menu_item_type_enum_resolver,
        conditional_enum=True,
    )
    action: ActionModel = ActionModel(
        default_factory=ActionModel,
    )


class MenuItemModel(BaseSettingsModel):
    _layout = "expanded"
    title: str = SettingsField("", title="Title")
    items: list[MenuItemDefinition] = SettingsField(
        default_factory=list,
    )


class CustomMenuItemDefinition(BaseSettingsModel):
    """Custom item Definition"""
    _layout = "expanded"

    item_type: str = SettingsField(
        "action",
        title="Type",
        enum_resolver=item_type_enum_resolver,
        conditional_enum=True,
    )
    action: ActionModel = ActionModel(
        default_factory=ActionModel,
    )
    menu: MenuItemModel = SettingsField(
        default_factory=MenuItemModel,
    )



class ScriptsmenuSettings(BaseSettingsModel):
    """Nuke script menu project settings."""
    _isGroup = True

    """# TODO: enhance settings with host api:
    - in api rename key `name` to `menu_name`
    """
    name: str = SettingsField("", title="Menu name")
    definition: list[CustomMenuItemDefinition] = SettingsField(
        default_factory=list,
        title="Definition",
        description="Scriptmenu Items Definition"
    )


DEFAULT_SCRIPTSMENU_SETTINGS = {
    "name": "Custom Tools",
    "definition": [
        {
            "item_type": "action",
            "action": {
                "title": "AYON Hiero Docs",
                "source_type": "python",
                "tooltip": "Open the AYON Hiero user doc page",
                "python": "import webbrowser\n\nwebbrowser.open(url='https://help.ayon.app/collections/1653741-hiero')",
                "file": "",
            }
        }
    ]
}
