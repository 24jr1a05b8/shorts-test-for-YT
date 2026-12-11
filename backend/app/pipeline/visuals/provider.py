"""
Visual asset provider abstraction (A4).

Mirrors `LLMProvider` (app/pipeline/llm/provider.py): every way of turning a
visual specification into a produced asset implements this interface, and the
service layer depends only on this interface and the plain dataclasses below —
never on a vendor SDK, HTTP client, or a specific generation service. No
concrete vendor is implemented yet (deliberately: the vendor choice is an open
question, docs/kids-shorts-workflow.md §12), so the application runs with no
visual provider configured at all.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.models.creation import VisualAssetType


@dataclass(frozen=True)
class VisualAssetRequest:
    """
    A provider-neutral request for the visual of one scene.

    Carries the full context a provider might need (topic, age target, plan,
    narration, brief) plus the deterministic `visual_description` built by
    app/pipeline/visuals/spec.py, and the requested aspect ratio/dimensions.
    """

    sequence: int
    scene_id: str | None
    topic: str
    age_target: str
    title: str
    learning_objective: str
    hook: str
    narration_text: str
    visual_brief: str
    visual_description: str
    aspect_ratio: str
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True)
class VisualAssetResult:
    """
    A normalized provider result, regardless of which provider produced it.

    All vendor-specific detail is reduced to these fields; `provider_asset_id`
    and `storage_key` stay optional so a provider that returns bytes inline
    (or a future provider that only references an asset) is equally valid.
    """

    asset_type: VisualAssetType = VisualAssetType.GENERATED_IMAGE
    provider: str = ""
    provider_asset_id: str | None = None
    storage_key: str | None = None
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None


class VisualAssetProvider(ABC):
    @abstractmethod
    def generate(self, request: VisualAssetRequest) -> VisualAssetResult:
        """
        Produce a visual asset for `request`.

        Raises:
            VisualAssetError (VisualGenerationFailedError): on any failure.
            Never lets a raw vendor SDK/HTTP exception escape.
        """