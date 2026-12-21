"""Deterministic Stage 1 inputs for the public transit example. No external clients."""

from hashlib import md5
from typing import Any, TypeVar
from uuid import UUID

from pydantic import BaseModel

from acog.core.config import Settings
from acog.integrations.openai_client import TokenUsage
from acog.integrations.storage_client import UploadResult

T = TypeVar("T", bound=BaseModel)
TITLE = "What makes a bus arrive in pairs?"
HOOK = "You wait ten minutes for a bus. Why do two turn up together?"
STEPS = [
    ("The first delay", "A busy stop slows one bus. More riders gather at the next stop."),
    ("The shrinking gap", "The following bus picks up fewer people and catches up."),
]
CLOSE = "Watch the gaps between buses on your next trip."


def plan() -> dict[str, Any]:
    return {
        "title_suggestion": TITLE,
        "topic_summary": "A two-stop explanation of bus bunching.",
        "target_audience": "City commuters",
        "hooks": [
            {"type": "question", "text": HOOK, "explanation": "Open on a familiar wait."},
            {
                "type": "story",
                "text": "The timetable says five minutes.",
                "explanation": "Set the scene.",
            },
        ],
        "intro": HOOK,
        "intro_duration_seconds": 15,
        "sections": [
            {
                "title": label,
                "key_points": [text],
                "duration_seconds": 30,
                "broll_suggestions": ["Route map"],
                "transition_to_next": "Follow the next bus.",
                "tone": "curious",
                "source_references": [],
            }
            for label, text in STEPS
        ],
        "conclusion": CLOSE,
        "conclusion_duration_seconds": 15,
        "calls_to_action": [
            {"type": "observe", "placement": "end", "text": CLOSE, "visual_cue": "Timetable"}
        ],
        "estimated_total_duration_seconds": 90,
        "key_facts": ["Dwell times vary.", "Passengers accumulate.", "Short gaps can shrink."],
        "visual_style_notes": "Two buses on a strip map.",
        "research_notes": "Fictional example.",
    }


def script() -> dict[str, Any]:
    def section(label: str, text: str, seconds: int) -> dict[str, Any]:
        return {
            "section_title": label,
            "total_duration_seconds": seconds,
            "transition_text": "",
            "segments": [
                {
                    "segment_type": "VO",
                    "text": text,
                    "duration_seconds": seconds,
                    "broll_description": "Moving route markers",
                    "tone_direction": "curious",
                    "visual_notes": label,
                }
            ],
        }

    opening = "Consider two buses scheduled five minutes apart."
    return {
        "title": TITLE,
        "hook_text": HOOK,
        "hook_type": "question",
        "intro": section("Opening", opening, 15),
        "main_sections": [section(label, text, 30) for label, text in STEPS],
        "conclusion": section("Closing", CLOSE, 15),
        "total_word_count": sum(
            len(line.split()) for line in [HOOK, opening, *(s[1] for s in STEPS), CLOSE]
        ),
        "estimated_duration_seconds": 90,
        "speaking_pace_wpm": 125,
        "cta_placements": [],
        "production_notes": "Leave space for map animation.",
    }


def metadata() -> dict[str, Any]:
    return {
        "title_options": [
            {"title": name, "style": "explainer", "hook_element": "delay", "seo_keywords": ["bus"]}
            for name in [TITLE, "The shrinking gap", "One stop, two buses"]
        ],
        "recommended_title": TITLE,
        "description": HOOK + " " + CLOSE,
        "description_short": HOOK,
        "tags": "bus transit city planning commute travel routes timing transport riders".split(),
        "category": "Education",
        "thumbnail_prompts": [
            {
                "concept": visual,
                "main_visual": visual,
                "text_overlay": "Two at once?",
                "emotion": "curiosity",
                "color_scheme": "navy and gold",
                "detailed_prompt": "Illustrate " + visual,
            }
            for visual in ["a pair of buses", "a crowded stop"]
        ],
        "recommended_thumbnail": 0,
        "chapters": [{"timestamp_seconds": 0, "title": "The wait"}],
        "end_screen_cta": CLOSE,
        "pinned_comment": HOOK,
        "social_posts": [],
        "target_keywords": ["bus bunching"],
        "secondary_keywords": ["commute"],
    }


class FixtureClient:
    def complete_with_schema(
        self, *, response_model: type[T], **_kwargs: Any
    ) -> tuple[T, TokenUsage]:
        build = {"EpisodePlan": plan, "GeneratedScript": script, "VideoMetadata": metadata}.get(
            response_model.__name__
        )
        if build is None:
            raise ValueError("Unsupported fixture schema")
        return response_model.model_validate(build()), TokenUsage(model="fixture")


class FixtureStorage:
    def __init__(self, settings: Settings) -> None:
        self.root = settings.fixture_dir

    def upload_episode_asset(
        self,
        *,
        data: bytes,
        episode_id: UUID,
        asset_type: str,
        file_extension: str,
        content_type: str,
    ) -> UploadResult:
        if (asset_type, file_extension) not in {
            ("plan", "json"),
            ("script", "md"),
            ("metadata", "json"),
        }:
            raise ValueError("Only Stage 1 artifacts are supported")
        key = f"{episode_id}/{asset_type}.{file_extension}"
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        checksum = md5(data, usedforsecurity=False).hexdigest()
        return UploadResult(
            bucket="fixture",
            key=key,
            uri=f"fixture://{key}",
            etag=checksum,
            content_type=content_type,
            file_size_bytes=len(data),
            checksum_md5=checksum,
        )
