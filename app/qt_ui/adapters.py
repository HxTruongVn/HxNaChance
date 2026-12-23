from __future__ import annotations


from dataclasses import dataclass


@dataclass(frozen=True)
class QtBinding:
    title: str
    build: str
    menu: str
    restore: str
    run: str = ""
    preview: str = ""
    choose: str = ""
    receive: str = ""
    pipeline: str = ""
    snapshot: str = ""
    cancel: str = ""
    busy: str = ""


# Trusted host callbacks only. A manifest cannot name arbitrary host methods.
BINDINGS = {
    "layout": QtBinding(
        "Layout Workshop", "_build_layout_tab", "_layout_menu", "_restore_layout_state_qt",
        "_run_layout", "_layout_preview_toggle_qt", "_choose_layout_source",
        "_receive_layout", "_run_layout_for_pipeline_qt",
        "_snapshot_layout_qt", "_cancel_layout_qt", "_layout_busy_qt",
    ),
    "onboarding": QtBinding(
        "Workshop Onboarding", "_build_workshop_onboarding_tab", "_onboarding_menu", "_restore_repo_state_qt",
        snapshot="_snapshot_repo_qt",
    ),
    "photo": QtBinding(
        "Photo Workshop", "_build_photo_tab", "_photo_menu", "_restore_photo_state_qt",
        "_run_photo", "_photo_preview_toggle_qt", "_choose_photo_source",
        "_receive_photo", "_run_photo_for_pipeline_qt",
        "_snapshot_photo_qt", "_cancel_photo_qt", "_photo_busy_qt",
    ),
}


def builtin_binding(descriptor) -> QtBinding | None:
    """Only bundled legacy workshops can opt into their matching compatibility adapter."""
    name = descriptor.ui.get("qt_adapter")
    if descriptor.self_hosted or not isinstance(name, str) or name != descriptor.workshop_id:
        return None
    return BINDINGS.get(name)


def is_process_launcher(descriptor) -> bool:
    module = descriptor.launcher.get("module")
    return (
        descriptor.self_hosted
        and descriptor.launcher.get("mode") == "process"
        and isinstance(module, str)
        and all(part.isidentifier() for part in module.split("."))
    )
