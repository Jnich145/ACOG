"""Guards for provider-free execution and Stage 1 scheduling."""

from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from acog.core.config import Settings
from acog.integrations.fixtures import FixtureClient, FixtureStorage
from acog.integrations.openai_client import OpenAIClient, get_openai_client
from acog.integrations.storage_client import StorageClient
from acog.models import Episode, Job, JobStatus
from acog.services.metadata import VideoMetadata
from acog.services.planning import EpisodePlan
from acog.services.scripting import GeneratedScript, ScriptService


def fixture_settings(**changes):
    options = {
        "text_mode": "fixture",
        "media_mode": "fake",
        "environment": "development",
        "openai_api_key": "",
        "elevenlabs_api_key": None,
        "heygen_api_key": None,
        "runway_api_key": None,
        "youtube_client_secret": None,
        "s3_access_key": "",
        "s3_secret_key": "",
        "s3_endpoint_url": None,
    }
    return Settings(_env_file=None, **(options | changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"media_mode": "real"},
        {"environment": "production"},
        {"environment": "staging"},
        {"openai_api_key": "placeholder"},
        {"s3_secret_key": "placeholder"},
        {"s3_endpoint_url": "http://localhost"},
        {"text_mode": "live"},
    ],
)
def test_rejects_mixed_or_missing_configuration(changes):
    with pytest.raises(ValidationError):
        fixture_settings(**changes)


def test_no_live_client_in_fixture_mode():
    settings = fixture_settings()
    with patch("acog.integrations.openai_client.OpenAI") as sdk, patch("boto3.client") as s3:
        with pytest.raises(ValueError):
            OpenAIClient(settings=settings)
        with pytest.raises(ValueError):
            StorageClient(settings=settings)
        client = get_openai_client(settings)
        assert isinstance(client, FixtureClient)
        for model in (EpisodePlan, GeneratedScript, VideoMetadata):
            output, usage = client.complete_with_schema(response_model=model)
            assert isinstance(output, model)
            assert usage.total_tokens == usage.estimated_cost_usd == 0
        sdk.assert_not_called()
        s3.assert_not_called()


def test_local_script_contains_narration_and_uses_stable_file(tmp_path, db: Session):
    settings = fixture_settings(fixture_dir=tmp_path)
    service = ScriptService(db=db, settings=settings)
    script, _ = FixtureClient().complete_with_schema(response_model=GeneratedScript)
    content = service._format_script_text(script).encode()
    assert b"The following bus picks up fewer people" in content
    assert script.total_word_count == service._count_words(script)
    store = FixtureStorage(settings)
    eid = uuid4()
    for _ in range(2):
        result = store.upload_episode_asset(
            data=content,
            episode_id=eid,
            asset_type="script",
            file_extension="md",
            content_type="text/markdown",
        )
        assert (tmp_path / result.key).read_bytes() == content
    assert len(list(tmp_path.rglob("*.md"))) == 1


def test_fixture_button_cannot_dispatch_on_live_api(client: TestClient, created_episode: Episode):
    with patch("acog.api.v1.pipeline.run_stage_1_pipeline") as task:
        send = task.apply_async
        response = client.post(
            f"/api/v1/pipeline/episodes/{created_episode.id}/run-stage-1?fixture_only=true"
        )
        assert response.status_code == 409
        send.assert_not_called()


def test_fixture_rejects_full_pipeline(client: TestClient, created_episode: Episode):
    with (
        patch("acog.api.v1.pipeline.get_settings", return_value=fixture_settings()),
        patch("acog.api.v1.pipeline.run_full_pipeline") as task,
    ):
        response = client.post(f"/api/v1/pipeline/episodes/{created_episode.id}/run-full")
        assert response.status_code == 409
        task.delay.assert_not_called()


def test_parent_reserved_before_queue_and_duplicate_blocked(
    client: TestClient, created_episode: Episode, db: Session
):
    path = f"/api/v1/pipeline/episodes/{created_episode.id}/run-stage-1"
    with patch("acog.api.v1.pipeline.run_stage_1_pipeline") as task:
        send = task.apply_async

        def observe(*, args, kwargs, task_id):
            assert args == (str(created_episode.id),)
            assert kwargs == {"expected_mode": "live"}
            assert db.query(Job).filter_by(celery_task_id=task_id).one().status == JobStatus.QUEUED

        send.side_effect = observe
        assert client.post(path).status_code == 202
        assert client.post(path).status_code in (400, 409, 422)
        send.assert_called_once()


def test_dispatch_failure_allows_retry(client: TestClient, created_episode: Episode, db: Session):
    path = f"/api/v1/pipeline/episodes/{created_episode.id}/run-stage-1"
    with patch("acog.api.v1.pipeline.run_stage_1_pipeline") as task:
        task.apply_async.side_effect = ConnectionError
        assert client.post(path).status_code == 503
    assert db.query(Job).filter_by(episode_id=created_episode.id).one().status == JobStatus.FAILED
    with patch("acog.api.v1.pipeline.run_stage_1_pipeline"):
        assert client.post(path).status_code == 202


@pytest.mark.parametrize(
    "metadata", [{}, {"version": "legacy", "generated_at": "unknown"}, ["old format"]]
)
def test_legacy_script_metadata_keeps_narration(
    client: TestClient, db: Session, created_episode: Episode, metadata
):
    created_episode.script = "Archived narration"
    created_episode.script_metadata = metadata
    db.commit()
    response = client.get(f"/api/v1/episodes/{created_episode.id}")
    assert response.status_code == 200
    assert response.json()["data"]["script"]["full_text"] == "Archived narration"


def test_asset_updates_preserve_pipeline_fields(
    client: TestClient, db: Session, created_episode: Episode
):
    from acog.models import Asset, AssetType

    asset = Asset(
        episode_id=created_episode.id,
        type=AssetType.SCRIPT,
        provider="fixture",
        uri="fixture://sample",
        asset_meta={"checksum": "saved"},
    )
    db.add(asset)
    db.commit()
    url = f"/api/v1/assets/{asset.id}"
    response = client.put(url, json={"metadata": {"label": "draft"}})
    assert response.status_code == 200
    assert response.json()["data"]["metadata"] == {"checksum": "saved", "label": "draft"}
    cleared = client.put(url, json={"metadata": {"label": None}})
    assert cleared.json()["data"]["metadata"] == {"checksum": "saved"}
    assert client.get(url + "/fixture").status_code == 404
    assert client.get(url + "/download").status_code == 409


def test_stage_one_parent_visible_before_child_jobs(
    client: TestClient, db: Session, created_episode: Episode
):
    db.add(
        Job(
            episode_id=created_episode.id,
            stage="stage_1_pipeline",
            status=JobStatus.QUEUED,
            input_params={},
        )
    )
    db.commit()
    status = client.get(f"/api/v1/pipeline/episodes/{created_episode.id}/status")
    assert status.json()["data"]["active_jobs"][0]["stage"] == "stage_1_pipeline"


def test_download_is_limited_to_local_fixture_files(
    tmp_path, client: TestClient, db: Session, created_episode: Episode
):
    from acog.models import Asset, AssetType

    asset = Asset(
        episode_id=created_episode.id,
        type=AssetType.SCRIPT,
        provider="fixture",
        uri="fixture://script",
    )
    db.add(asset)
    db.commit()
    folder = tmp_path / str(created_episode.id)
    folder.mkdir()
    (folder / "script.md").write_bytes(b"Fixture narration")
    url = f"/api/v1/assets/{asset.id}"
    with patch(
        "acog.api.v1.assets.get_settings", return_value=fixture_settings(fixture_dir=tmp_path)
    ):
        response = client.get(url + "/fixture")
        assert response.status_code == 200
        assert response.content == b"Fixture narration"
        asset.provider = "live"
        db.commit()
        assert client.get(url + "/fixture").status_code == 404
        assert client.get(url + "/download").status_code == 409
