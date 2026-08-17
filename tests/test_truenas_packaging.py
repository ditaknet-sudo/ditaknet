"""Static regression tests for TrueNAS Compose and catalog packaging."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load_validator():
    path = ROOT / "scripts/validate_truenas.py"
    spec = importlib.util.spec_from_file_location("validate_truenas", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _yaml(relative: str) -> dict:
    value = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def test_offline_truenas_gate_passes() -> None:
    validator = _load_validator()
    assert validator.validate() == []


def test_truenas_validator_accepts_release_workflow_prerelease_versions() -> None:
    validator = _load_validator()

    for version in ("2.0.2", "2.0.3-beta.1", "2.0.3-rc.1"):
        assert validator.SOURCE_VERSION.fullmatch(version)
    for invalid in ("2.0", "2.0.3-alpha.1", "v2.0.3", "2.0.3-beta"):
        assert validator.SOURCE_VERSION.fullmatch(invalid) is None


def test_custom_app_bridge_and_host_are_mutually_exclusive() -> None:
    bridge = _yaml("truenas/docker-compose.yml")["services"]["ditaknet"]
    host = _yaml("truenas/docker-compose.host-network.yml")["services"]["ditaknet"]

    assert "network_mode" not in bridge
    assert bridge["ports"] == [
        "${DITAKNET_BIND_ADDRESS:-0.0.0.0}:${DITAKNET_PORT:-5833}:5833/tcp"
    ]
    assert host["network_mode"] == "host"
    assert "ports" not in host

    for service in (bridge, host):
        assert service["user"] == "568:568"
        assert service["read_only"] is True
        assert service["privileged"] is False
        assert service["cap_drop"] == ["ALL"]
        assert service["cap_add"] == ["NET_RAW"]
        assert service["security_opt"] == ["no-new-privileges=true"]
        assert service["pull_policy"] == "missing"
        assert {mount["target"] for mount in service["volumes"]} == {
            "/app/data",
            "/app/logs",
            "/app/backups",
            "/app/plugins",
        }
        assert all(
            mount["bind"]["create_host_path"] is False for mount in service["volumes"]
        )


def test_install_via_yaml_custom_app_contract() -> None:
    compose = _yaml("truenas/ditaknet-compose.yaml")
    assert compose["name"] == "ditaknet"
    assert set(compose["services"]) == {"ditaknet"}

    service = compose["services"]["ditaknet"]
    assert service["container_name"] == "ditaknet"
    assert service["image"] == "ghcr.io/ditaknet-sudo/ditaknet:latest"
    assert "build" not in service
    assert service["pull_policy"] == "always"
    assert service["restart"] == "unless-stopped"
    assert service["ports"] == ["5833:5833/tcp"]
    assert service["user"] == "568:568"
    assert service["read_only"] is True
    assert service["privileged"] is False
    assert service["cap_drop"] == ["ALL"]
    assert service["cap_add"] == ["NET_RAW"]

    environment = service["environment"]
    assert environment["TZ"] == "Etc/UTC"
    assert environment["APP_PORT"] == "5833"
    assert environment["DATABASE_URL"] == "sqlite:////app/data/ditaknet.db"
    assert environment["DATA_DIR"] == "/app/data"
    assert environment["BACKUP_DIR"] == "/app/backups"
    assert environment["LOG_DIR"] == "/app/logs"
    assert environment["PLUGIN_DIR"] == "/app/plugins"
    assert not {
        "ADMIN_PASSWORD",
        "SECRET_KEY",
        "SESSION_SECRET",
        "JWT_SECRET",
        "TELEGRAM_BOT_TOKEN",
        "AGENT_REGISTRATION_KEY",
    }.intersection(environment)

    mounts = {mount["target"]: mount for mount in service["volumes"]}
    assert set(mounts) == {
        "/app/data",
        "/app/backups",
        "/app/logs",
        "/app/config",
        "/app/plugins",
    }
    assert all(
        mount["bind"]["create_host_path"] is False for mount in mounts.values()
    )

    health_test = " ".join(str(item) for item in service["healthcheck"]["test"])
    assert "http://127.0.0.1:5833/health" in health_test
    assert "data.get('status') == 'healthy'" in health_test


def test_custom_app_install_guide_covers_the_operator_flow() -> None:
    guide = (
        ROOT / "DOCUMENTS_OUTSIDE_SERVER/TRUENAS_APP_INSTALL_GUIDE.md"
    ).read_text(encoding="utf-8")

    for required in (
        "Apps → Discover Apps",
        "Install via YAML",
        "Apps → Installed Applications",
        "http://TRUENAS_IP:5833",
        "http://TRUENAS_IP:5833/health",
        "View Logs",
        "ghcr.io/ditaknet-sudo/ditaknet:latest",
        "/app/data",
        "/app/backups",
        "/app/logs",
        "/app/config",
        "Validation checklist",
        "Custom App",
    ):
        assert required in guide
    assert "official TrueNAS catalog application" in " ".join(guide.split())


def test_catalog_uses_locked_official_library_and_release_image() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    lock = json.loads(
        (ROOT / "truenas-catalog/upstream-library.json").read_text(encoding="utf-8")
    )
    app = _yaml("truenas-catalog/ix-dev/community/ditaknet/app.yaml")
    values = _yaml("truenas-catalog/ix-dev/community/ditaknet/ix_values.yaml")

    assert app["app_version"] == version
    assert app["lib_version"] == lock["version"]
    assert app["lib_version_hash"] == lock["sha256"]
    assert len(app["lib_version_hash"]) == 64
    assert values["images"]["image"] == {
        "repository": "ghcr.io/ditaknet-sudo/ditaknet",
        "tag": version,
    }
    assert app["run_as_context"][0]["uid"] == 568
    assert app["run_as_context"][0]["gid"] == 568
    assert app["categories"] == ["monitoring"]
    assert app["maintainers"] == [
        {
            "email": "dev@truenas.com",
            "name": "truenas",
            "url": "https://www.truenas.com/",
        }
    ]
    assert "https://apps.truenas.com/catalog/ditaknet_community/" in app["sources"]

    item = _yaml("truenas-catalog/ix-dev/community/ditaknet/item.yaml")
    assert set(item) == {"categories", "icon_url", "screenshots", "tags"}
    assert item["categories"] == app["categories"]
    assert item["icon_url"] == app["icon"]
    assert item["screenshots"] == app["screenshots"]


def test_catalog_image_tag_is_not_user_controlled() -> None:
    questions = (
        ROOT / "truenas-catalog/ix-dev/community/ditaknet/questions.yaml"
    ).read_text(encoding="utf-8")
    template = (
        ROOT / "truenas-catalog/ix-dev/community/ditaknet/templates/docker-compose.yaml"
    ).read_text(encoding="utf-8")

    assert "image_tag" not in questions
    assert "image_tag" not in template
    assert "values.images" not in template
    assert '{"container_port": 5833}' in template
    assert 'c1.set_network_mode("host")' in template


def test_catalog_values_cover_network_storage_and_permission_migration() -> None:
    directory = ROOT / "truenas-catalog/ix-dev/community/ditaknet/templates/test_values"
    basic = _yaml(str((directory / "basic-values.yaml").relative_to(ROOT)))
    host = _yaml(str((directory / "host-network-values.yaml").relative_to(ROOT)))
    host_path = _yaml(str((directory / "host-path-values.yaml").relative_to(ROOT)))
    host_path_acl = _yaml(
        str((directory / "host-path-acl-values.yaml").relative_to(ROOT))
    )

    assert basic["network"]["host_network"] is False
    assert host["network"]["host_network"] is True
    assert host_path["network"]["web_port"]["port_number"] == 15833
    for values in (basic, host, host_path, host_path_acl):
        assert values["run_as"] == {"user": 568, "group": 568}
        assert set(values["storage"]) == {"data", "logs", "backups", "plugins"}
    assert all(
        storage["host_path_config"]["auto_permissions"] is True
        for storage in host_path["storage"].values()
    )
    assert all(
        storage["host_path_config"]["acl_enable"] is True
        and storage["host_path_config"]["acl"]["path"]
        for storage in host_path_acl["storage"].values()
    )


def test_migration_and_rollback_docs_have_required_safety_steps() -> None:
    install = (ROOT / "docs/TRUENAS-INSTALL.md").read_text(encoding="utf-8")
    upgrade = (ROOT / "docs/UPGRADE.md").read_text(encoding="utf-8")
    safety = (ROOT / "docs/UPDATE_AND_MIGRATION_SAFETY.md").read_text(encoding="utf-8")

    assert "568:568" in install
    assert "Create an application backup and a recursive snapshot" in install
    assert "Do not use `chmod 777`" in install
    assert "/health/deep" in upgrade
    assert 'payload["version"] == os.environ["EXPECTED_VERSION"]' in upgrade
    assert "Stop every container" in safety
    assert "`image_only`" in safety
    assert "only accepted policy values are `state_restore_required` and" in safety
    assert "offline_restore" in safety
    assert "wal_checkpoint(TRUNCATE)" in safety
    assert "Offline recovery" in safety


def test_official_catalog_submission_pack_contract() -> None:
    base = ROOT / "truenas-official-catalog/ix-dev/community/ditaknet"
    required = {
        "app.yaml",
        "ix_values.yaml",
        "questions.yaml",
        "README.md",
        "templates/docker-compose.yaml",
        "templates/test_values/basic-values.yaml",
        "templates/test_values/discovery-values.yaml",
    }
    assert all((base / relative).is_file() for relative in required)

    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    app = _yaml(str((base / "app.yaml").relative_to(ROOT)))
    values = _yaml(str((base / "ix_values.yaml").relative_to(ROOT)))

    assert app["name"] == "ditaknet"
    assert app["title"] == "DitakNet"
    assert app["train"] == "community"
    assert app["categories"] == ["monitoring"]
    assert app["description"] == (
        "Self-hosted monitoring server for local business networks, devices, "
        "services, alerts, backups, and infrastructure visibility."
    )
    assert app["home"] == "https://ditaknet.com"
    assert app["app_version"] == version
    assert app["version"] == "1.0.0"
    assert app["lib_version"] == "2.3.11"
    assert app["lib_version_hash"] == (
        "874636814efb275e5276ea9d709b7cd665fed42bb1d50328e853d9253a2e1229"
    )
    assert app["run_as_context"][0]["uid"] == 568
    assert app["run_as_context"][0]["gid"] == 568
    assert app["capabilities"] == [
        {
            "description": "DitakNet is able to use raw and packet sockets",
            "name": "NET_RAW",
        }
    ]
    assert app["screenshots"] == []
    assert values["images"]["image"] == {
        "repository": "ghcr.io/ditaknet-sudo/ditaknet",
        "tag": version,
    }
    assert values["consts"]["internal_web_port"] == 5833


def test_official_catalog_questions_and_render_modes_are_safe() -> None:
    base = ROOT / "truenas-official-catalog/ix-dev/community/ditaknet"
    questions = _yaml(str((base / "questions.yaml").relative_to(ROOT)))
    top = {question["variable"]: question for question in questions["questions"]}

    assert top["TZ"]["schema"]["default"] == "Asia/Yerevan"
    ditaknet = {
        item["variable"]: item for item in top["ditaknet"]["schema"]["attrs"]
    }
    assert ditaknet["enable_network_discovery"]["schema"]["default"] is False

    network = {
        item["variable"]: item for item in top["network"]["schema"]["attrs"]
    }
    web_port = {
        item["variable"]: item
        for item in network["web_port"]["schema"]["attrs"]
    }
    assert web_port["port_number"]["schema"]["default"] == 5833

    storage = {
        item["variable"]: item for item in top["storage"]["schema"]["attrs"]
    }
    assert set(storage) == {"data", "backups", "logs", "config", "plugins"}
    assert all(
        item["schema"]["attrs"][0]["schema"]["default"] == "ix_volume"
        for item in storage.values()
    )

    questions_text = (base / "questions.yaml").read_text(encoding="utf-8").lower()
    for forbidden in ("license", "trial", "payment", "activation", "secret_key"):
        assert forbidden not in questions_text

    template = (base / "templates/docker-compose.yaml").read_text(encoding="utf-8")
    assert 'c1.set_user(values.run_as.user, values.run_as.group)' in template
    assert 'c1.set_read_only(True)' in template
    assert 'c1.add_caps(["NET_RAW"])' in template
    assert "if values.ditaknet.enable_network_discovery" in template
    assert "http://127.0.0.1:5833/health" in template
    assert "data.get('status') == 'healthy'" in template
    assert 'c1.environment.add_env("APP_HOST", "0.0.0.0")' in template
    assert 'c1.environment.add_env("APP_PORT", values.consts.internal_web_port)' in template
    assert 'c1.environment.add_env("PYTHONUNBUFFERED", "1")' in template
    for target in ("data", "backups", "logs", "config", "plugins"):
        assert f'c1.add_storage("/app/{target}"' in template

    basic = _yaml(
        str((base / "templates/test_values/basic-values.yaml").relative_to(ROOT))
    )
    discovery = _yaml(
        str((base / "templates/test_values/discovery-values.yaml").relative_to(ROOT))
    )
    assert basic["ditaknet"]["enable_network_discovery"] is False
    assert discovery["ditaknet"]["enable_network_discovery"] is True
    assert basic["network"]["web_port"]["port_number"] == 30080
    assert discovery["network"]["web_port"]["port_number"] == 30081
    for test_values in (basic, discovery):
        assert test_values["run_as"] == {"user": 568, "group": 568}
        assert set(test_values["storage"]) == {
            "data",
            "backups",
            "logs",
            "config",
            "plugins",
        }


def test_official_catalog_submission_docs_state_the_visibility_blockers() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    guide = (
        ROOT / "DOCUMENTS_OUTSIDE_SERVER/TRUENAS_COMMUNITY_APP_SUBMISSION_GUIDE.md"
    ).read_text(encoding="utf-8")
    report = (
        ROOT
        / "DOCUMENTS_OUTSIDE_SERVER/audit-reports/DITAKNET_TRUENAS_CATALOG_READINESS_REPORT.md"
    ).read_text(encoding="utf-8")

    for required in (
        "not yet available in TrueNAS Discover",
        "Custom App",
        "Install via YAML",
        f"ghcr.io/ditaknet-sudo/ditaknet:{version}",
        "truenas/apps",
        "media.sys.truenas.net/apps",
        "Preferred Trains",
        "Refresh Catalog",
    ):
        assert required in guide
    assert "Visible in TrueNAS Discover now:** **No" in report
    assert "One external blocker" in report
