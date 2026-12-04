"""Database schema bootstrap, initial admin/project seeding, and restart recovery."""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from mat_server.core.config import get_settings
from mat_server.core.security import encrypt_secret, hash_password
from mat_server.db.session import get_engine, get_session_factory
from mat_server.models.orm import AgentConfig, Device, ModelProvider, Project, User, Worker
from mat_shared.ids import new_id, utc_now
from mat_shared.rules.defaults import default_project_settings

logger = logging.getLogger(__name__)


def _schema_sql_path() -> Path:
    return Path(__file__).resolve().parents[4] / "scripts" / "sql" / "schema.sql"


async def apply_schema_if_needed(engine: AsyncEngine | None = None) -> None:
    eng = engine or get_engine()
    sql_path = _schema_sql_path()
    raw = sql_path.read_text(encoding="utf-8")
    lines = [line for line in raw.splitlines() if not line.strip().startswith("--")]
    stmts = [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
    async with eng.begin() as conn:
        # Upgrade additive columns on EXISTING local SQLite databases BEFORE running schema.sql indexes
        dev_cols = {
            row[1] for row in (await conn.execute(text("PRAGMA table_info(devices)"))).fetchall()
        }
        if dev_cols and "hardware_json" not in dev_cols:
            await conn.execute(
                text("ALTER TABLE devices ADD COLUMN hardware_json JSON NOT NULL DEFAULT '{}'")
            )
        mp_cols = {
            row[1]
            for row in (await conn.execute(text("PRAGMA table_info(model_providers)"))).fetchall()
        }
        if mp_cols and "project_id" not in mp_cols:
            await conn.execute(
                text("ALTER TABLE model_providers ADD COLUMN project_id VARCHAR(36)")
            )
        ac_cols = {
            row[1]
            for row in (await conn.execute(text("PRAGMA table_info(agent_configs)"))).fetchall()
        }
        if ac_cols and "project_id" not in ac_cols:
            await conn.execute(text("ALTER TABLE agent_configs ADD COLUMN project_id VARCHAR(36)"))
        if ac_cols:
            await conn.execute(text("DROP INDEX IF EXISTS uk_agent_configs_agent_name"))

        for stmt in stmts:
            await conn.execute(text(stmt))


async def seed_initial_data(session: AsyncSession) -> None:
    settings = get_settings()
    now = utc_now()

    # 1. Seed initial admin user (FR-F01-03)
    existing_user = (
        await session.execute(select(User).where(User.username == settings.aa_admin_username))
    ).scalar_one_or_none()
    if existing_user is None:
        session.add(
            User(
                id=new_id(),
                username=settings.aa_admin_username,
                password_hash=hash_password(settings.aa_admin_password),
                is_active=True,
                created_at=now,
                updated_at=now,
            )
        )
        logger.info("Seeded initial admin user: %s", settings.aa_admin_username)

    # 2. Seed default project if none exists
    existing_proj = (
        await session.execute(
            select(Project)
            .where(Project.deleted_at.is_(None))
            .order_by(Project.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing_proj is None:
        existing_proj = Project(
            id=new_id(),
            name="MAT Demo 商城",
            description="默认 Android 自动化验收与演示项目",
            settings_json=default_project_settings(),
            created_at=now,
            updated_at=now,
        )
        session.add(existing_proj)
        await session.flush()
        logger.info("Seeded default project: MAT Demo 商城")

    default_proj_id = existing_proj.id

    # Backfill legacy global models/agents to default project (isolation upgrade)
    legacy_models = (
        (await session.execute(select(ModelProvider).where(ModelProvider.project_id.is_(None))))
        .scalars()
        .all()
    )
    for lm in legacy_models:
        lm.project_id = default_proj_id
    legacy_agents = (
        (await session.execute(select(AgentConfig).where(AgentConfig.project_id.is_(None))))
        .scalars()
        .all()
    )
    for la in legacy_agents:
        la.project_id = default_proj_id

    # 3. Optional seed model provider from local .env (scoped to default project)
    if settings.aa_seed_model_base_url and settings.aa_seed_model_id:
        existing_model = (
            await session.execute(
                select(ModelProvider).where(
                    ModelProvider.project_id == default_proj_id,
                    ModelProvider.model_name == settings.aa_seed_model_id,
                    ModelProvider.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing_model is None:
            model_id = new_id()
            base = settings.aa_seed_model_base_url.strip()
            is_local = any(
                host in base.lower() for host in ("127.0.0.1", "localhost", "10.", "192.168.")
            )
            session.add(
                ModelProvider(
                    id=model_id,
                    project_id=default_proj_id,
                    name=settings.aa_seed_model_name or settings.aa_seed_model_id,
                    provider_type="OPENAI_COMPAT",
                    base_url=base,
                    api_key_encrypted=encrypt_secret(
                        settings.aa_seed_model_api_key, settings.aa_secret_key
                    ),
                    model_name=settings.aa_seed_model_id,
                    supports_vision=True,
                    is_local=is_local,
                    coord_mode="normalized_1000",
                    input_price_per_1k=0.003,
                    output_price_per_1k=0.010,
                    is_coord_verified=False,
                    is_enabled=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            for agent_name, temp in (
                ("EXPLORER", 0.2),
                ("CODE_HEALING", 0.0),
                ("SMART_VERIFIER", 0.0),
                ("DIAGNOSTICIAN", 0.0),
            ):
                existing_route = (
                    await session.execute(
                        select(AgentConfig).where(
                            AgentConfig.project_id == default_proj_id,
                            AgentConfig.agent_name == agent_name,
                        )
                    )
                ).scalar_one_or_none()
                if existing_route is None:
                    session.add(
                        AgentConfig(
                            id=new_id(),
                            project_id=default_proj_id,
                            agent_name=agent_name,
                            primary_model_id=model_id,
                            backup_model_id=None,
                            temperature=temp,
                            max_tokens=4096,
                            updated_at=now,
                        )
                    )
            logger.info("Seeded project model provider: %s", settings.aa_seed_model_id)

    # 4. Startup stale-lock recovery (PRD 5.2 #3)
    workers = (
        (await session.execute(select(Worker).where(Worker.status == "ONLINE"))).scalars().all()
    )
    for w in workers:
        w.status = "OFFLINE"
        w.updated_at = now
    devices = (
        (
            await session.execute(
                select(Device).where(Device.status.in_(["BUSY", "DEBUGGING", "IDLE"]))
            )
        )
        .scalars()
        .all()
    )
    for d in devices:
        d.status = "OFFLINE"
        d.locked_by = None
        d.lease_expires_at = None
        d.updated_at = now

    await session.commit()


async def bootstrap_database(engine: AsyncEngine | None = None) -> None:
    await apply_schema_if_needed(engine)
    factory = get_session_factory()
    async with factory() as session:
        await seed_initial_data(session)
