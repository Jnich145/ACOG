"""Edge cases for the API, workers and third-party boundaries. No provider calls."""

from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from acog.core.config import Settings
from acog.core.exceptions import ExternalServiceError, PipelineError, ValidationError
from acog.integrations.elevenlabs_client import ElevenLabsClient
from acog.integrations.fixtures import FixtureClient
from acog.models import Asset, AssetType, Episode, EpisodeStatus, Job, JobStatus
from acog.services.metadata import MetadataService
from acog.services.planning import PlanningService
from acog.services.scripting import ScriptService
from acog.workers.celery_app import calculate_retry_countdown
from acog.workers.tasks import pipeline
from acog.workers.tasks.pipeline import _configured_id, _require_upload


def test_settings_derived_values_follow_config() -> None:
    settings = Settings(_env_file=None, database_url="postgresql+asyncpg://localhost/demo")
    assert settings.is_development is True
    assert settings.sync_database_url == "postgresql://localhost/demo"
    other = settings.model_copy(update={"environment": "production"})
    assert other.is_development is False
    assert other.model_dump()["is_production"] is True


def test_assets_are_explicit_and_exclude_deleted(
    db: Session, client: TestClient, created_episode: Episode
) -> None:
    for deleted in (None, datetime.now(UTC)):
        db.add(
            Asset(
                episode_id=created_episode.id,
                type=AssetType.SCRIPT,
                name="internal/episode/script.md",
                uri="fixture://deleted" if deleted else "fixture://current",
                deleted_at=deleted,
            )
        )
    db.commit()
    path = f"/api/v1/episodes/{created_episode.id}"
    for suffix in ("", "?include_assets=false"):
        data = client.get(path + suffix).json()["data"]
        assert data["asset_count"] == 1
        assert data["assets"] == []
    assets = client.get(path + "?include_assets=true").json()["data"]["assets"]
    assert len(assets) == 1
    assert set(assets[0]) == {"id", "type", "filename"}
    active = (
        db.query(Asset)
        .filter(Asset.episode_id == created_episode.id, Asset.deleted_at.is_(None))
        .one()
    )
    assert assets == [
        {"id": str(active.id), "type": AssetType.SCRIPT.value, "filename": "script.md"}
    ]
    for stored, expected in ((r"folder\script.md", "script.md"), (None, None)):
        active.name = stored
        db.commit()
        visible = client.get(path + "?include_assets=true").json()["data"]["assets"]
        assert visible[0]["filename"] == expected


def test_malformed_legacy_state_cannot_complete_stage(created_episode: Episode) -> None:
    created_episode.pipeline_state = {"metadata": "completed", "planning": {"status": 1}}
    for stage in ("metadata", "planning", "scripting"):
        assert created_episode.get_stage_status(stage) == "pending"


def test_regeneration_rejects_missing_topic_before_call(
    db: Session, created_episode: Episode
) -> None:
    provider = Mock()
    created_episode.title = None
    with pytest.raises(ValidationError, match="topic"):
        PlanningService(db, provider).regenerate_plan(created_episode.id)
    provider.complete_with_schema.assert_not_called()


def test_regeneration_passes_editorial_direction(db: Session, created_episode: Episode) -> None:
    service = MetadataService(db, Mock())
    with patch.object(service, "generate_metadata") as generate:
        service.regenerate_titles(created_episode.id, ["how-to"], ["transit"])
        generate.assert_called_once_with(
            created_episode.id, refinement="Title styles: how-to\nEmphasize: transit"
        )
        service.regenerate_thumbnail_prompts(created_episode.id, "ink")
        generate.assert_called_with(created_episode.id, refinement="Thumbnail style: ink")


def test_voiceover_keeps_original_order(db: Session, created_episode: Episode) -> None:
    created_episode.script = "[VO: First] [BROLL: silent] [AVATAR: Second] [VO: Last]"
    assert ScriptService(db, Mock()).extract_voiceover_text(created_episode.id) == (
        "First\n\nSecond\n\nLast"
    )


def test_missing_media_upload_fails_before_asset_creation() -> None:
    with pytest.raises(PipelineError, match="upload"):
        _require_upload(None, "audio", "sample")


def test_subscription_requires_object() -> None:
    client = Mock(spec=ElevenLabsClient)
    client._get.return_value.json.return_value = []
    with pytest.raises(ExternalServiceError, match="subscription"):
        ElevenLabsClient.get_user_subscription_info(client)


def test_retry_schedule_uses_stage_cap_and_fallback() -> None:
    assert calculate_retry_countdown("planning", 10) == 120
    assert calculate_retry_countdown("other", 1) == 40


def test_editorial_preferences_reach_provider_prompt(db: Session, created_episode: Episode) -> None:
    created_episode.script = "Public transit"
    provider = Mock(wraps=FixtureClient())
    service = MetadataService(db, provider)
    service.regenerate_thumbnail_prompts(created_episode.id, "ink drawing")
    prompt = provider.complete_with_schema.call_args.kwargs["messages"][0]["content"]
    assert "Thumbnail style: ink drawing" in prompt


@pytest.mark.parametrize("field", ["voice_id", "avatar_id"])
def test_default_provider_selection_is_only_for_missing_values(field: str) -> None:
    assert _configured_id(None, field) is None
    assert _configured_id("", field) is None
    assert _configured_id("sample", field) == "sample"
    for value in (23, "   ", {}, " leading"):
        with pytest.raises(ValidationError, match=field):
            _configured_id(value, field)


@pytest.mark.parametrize("stage", ["audio", "avatar"])
def test_invalid_configuration_stops_media_job(
    db: Session, created_episode: Episode, stage: str
) -> None:
    created_episode.status = EpisodeStatus.AUDIO
    created_episode.script = "[AVATAR: A test line]"
    created_episode.pipeline_state = {
        name: {"status": "completed"} for name in ("scripting", "metadata")
    }
    created_episode.channel.voice_profile = {"voice_id": "   "}
    created_episode.channel.avatar_profile = {"avatar_id": 123}
    db.commit()
    task = pipeline.run_audio_stage if stage == "audio" else pipeline.run_avatar_stage
    settings = Settings(_env_file=None, media_mode="real")
    with (
        patch.object(pipeline, "get_db_session", return_value=nullcontext(db)),
        patch.object(pipeline, "get_settings", return_value=settings),
        patch.object(pipeline, "ElevenLabsClient") as audio,
        patch.object(pipeline, "HeyGenClient") as avatar,
        patch.object(pipeline, "ScriptService") as scripts,
        patch.object(task, "retry") as retry,
    ):
        scripts.return_value.extract_voiceover_text.return_value = "Sample"
        result = task.run(str(created_episode.id))
    retry.assert_not_called()
    audio.assert_not_called()
    avatar.assert_not_called()
    assert not result["success"]
    job = db.query(Job).filter_by(episode_id=created_episode.id, stage=stage).one()
    field = "voice_id" if stage == "audio" else "avatar_id"
    assert field in result["error"]
    assert field in job.error_message
    assert job.status == JobStatus.FAILED
    assert created_episode.status == EpisodeStatus.FAILED
    assert created_episode.get_stage_status(stage) == "failed"
