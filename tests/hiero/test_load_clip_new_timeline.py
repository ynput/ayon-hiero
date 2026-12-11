"""Load as clip with "New timeline": one new timeline per load action.

The loader kept the timeline of its first load on the class, so every later
load action (the loader tool reuses its plugin classes for a while) went
into that first timeline instead of a new one.
"""

import importlib.util
import os

import pytest

LOAD_CLIP_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "client",
    "ayon_hiero",
    "plugins",
    "load",
    "load_clip.py",
)


@pytest.fixture
def load_clip_class(monkeypatch, frame_coded_sequence):
    from ayon_hiero.api import plugin

    spec = importlib.util.spec_from_file_location(
        "_ayon_hiero_tests_load_clip", LOAD_CLIP_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    load_clip = module.LoadClip

    monkeypatch.setattr(
        plugin,
        "get_representation_path_from_context",
        lambda context: frame_coded_sequence,
    )
    monkeypatch.setattr(
        load_clip, "filepath_from_context", lambda self, context: (
            frame_coded_sequence
        )
    )
    monkeypatch.setattr(load_clip, "set_item_color", lambda *args: None)
    return load_clip


def _context(product_name):
    attributes = {
        "fps": 25.0,
        "handleStart": 0,
        "handleEnd": 0,
        "clipIn": 0,
        "clipOut": 99,
    }
    return {
        "project": {"name": "test"},
        "folder": {"name": "sh010", "path": "/shots/sh010",
                   "attrib": attributes},
        "product": {"name": product_name, "id": f"{product_name}-id"},
        "version": {
            "id": f"{product_name}-v1",
            "productId": f"{product_name}-id",
            "version": 1,
            "attrib": {"frameStart": 1001, "frameEnd": 1100},
        },
        "representation": {
            "id": f"{product_name}-exr",
            "name": "exr",
            "context": {
                "folder": {"name": "sh010"},
                "product": {"name": product_name},
                "representation": "exr",
                "frame": "1001",
            },
        },
    }


def _load(load_clip, product_name, options):
    track_item = load_clip().load(
        _context(product_name), product_name, None, options
    )
    return track_item.parent().parent().guid()


def test_each_load_action_gets_its_own_new_timeline(
    project, load_clip_class
):
    first = _load(load_clip_class, "plateMain", {"load_to": "New timeline"})
    second = _load(load_clip_class, "plateBg", {"load_to": "New timeline"})

    assert first != second


def test_one_load_action_puts_all_products_on_one_new_timeline(
    project, load_clip_class
):
    options = {"load_to": "New timeline"}
    first = _load(load_clip_class, "plateMain", options)
    second = _load(load_clip_class, "plateBg", options)

    assert first == second
