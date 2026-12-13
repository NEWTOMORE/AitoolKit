"""Local Model Registry, Live Hugging Face Discovery, Staged Installer & Rollback."""

from .registry import (
    ROLES,
    assign_role,
    find_registered_model,
    get_model_for_role,
    list_models,
    load_registry,
    record_benchmark,
    rollback_role,
    sync_installed_models,
    update_model_config,
)

__all__ = [
    "ROLES",
    "assign_role",
    "find_registered_model",
    "get_model_for_role",
    "list_models",
    "load_registry",
    "record_benchmark",
    "rollback_role",
    "sync_installed_models",
    "update_model_config",
]
