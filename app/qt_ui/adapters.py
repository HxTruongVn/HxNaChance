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


# Trusted host callbacks only. A manifest cannot name arbitrary host methods.
BINDINGS = {
    "layout": QtBinding(
        "Layout Workshop", "_build_layout_tab", "_layout_menu", "_restore_layout_state_qt",
        "_run_layout", "_layout_preview_toggle_qt", "_choose_layout_source",
        "_receive_layout", "_run_layout_for_pipeline_qt",
    ),
    "onboarding": QtBinding(
        "Workshop Onboarding", "_build_workshop_onboarding_tab", "_onboarding_menu", "_restore_repo_state_qt",
    ),
    "photo": QtBinding(
        "Photo Workshop", "_build_photo_tab", "_photo_menu", "_restore_photo_state_qt",
        "_run_photo", "_photo_preview_toggle_qt", "_choose_photo_source",
        "_receive_photo", "_run_photo_for_pipeline_qt",
    ),
}
