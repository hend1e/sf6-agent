"""Durable state shared by the API and the independent video worker."""

import json
import os
from pathlib import Path

import asyncpg

ROOT = Path(os.getenv("RECORDINGS", "/recordings"))
SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS agent_runs (
    id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(),
    request jsonb NOT NULL, result jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recordings (
    id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(),
    title text NOT NULL, player text NOT NULL, opponent text NOT NULL, side text NOT NULL,
    source text NOT NULL, status text NOT NULL, progress int NOT NULL DEFAULT 0,
    file_bytes bigint NOT NULL DEFAULT 0, error text, lease_until timestamptz,
    attempt int NOT NULL DEFAULT 0, revision int NOT NULL DEFAULT 0,
    meta jsonb, events jsonb NOT NULL DEFAULT '[]', report jsonb,
    parent_task uuid, content_hash text
);
ALTER TABLE recordings ADD COLUMN IF NOT EXISTS archived_at timestamptz;
ALTER TABLE recordings ADD COLUMN IF NOT EXISTS info_revision int NOT NULL DEFAULT 0;
ALTER TABLE recordings ADD COLUMN IF NOT EXISTS match_result text NOT NULL DEFAULT 'unknown';
CREATE INDEX IF NOT EXISTS recordings_queue ON recordings(status,created_at);
CREATE TABLE IF NOT EXISTS training (
    id uuid PRIMARY KEY, recording_id uuid NOT NULL REFERENCES recordings(id),
    created_at timestamptz NOT NULL DEFAULT now(), rule_id text NOT NULL,
    goal int NOT NULL, reps int NOT NULL DEFAULT 0, title text NOT NULL,
    instruction text NOT NULL, baseline jsonb NOT NULL,
    completed_at timestamptz, UNIQUE(recording_id,rule_id)
);
ALTER TABLE training ADD COLUMN IF NOT EXISTS progress_revision int NOT NULL DEFAULT 0;
ALTER TABLE training ALTER COLUMN recording_id DROP NOT NULL;
ALTER TABLE training ADD COLUMN IF NOT EXISTS origin_message uuid;
CREATE UNIQUE INDEX IF NOT EXISTS training_origin ON training(origin_message);
CREATE TABLE IF NOT EXISTS conversations (
    id uuid PRIMARY KEY, title text NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
    turn_count int NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS conversation_turns (
    id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    position int NOT NULL, question text NOT NULL, answer jsonb NOT NULL,
    recording_id uuid REFERENCES recordings(id), revision int,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(conversation_id,position)
);
CREATE INDEX IF NOT EXISTS recording_retests ON recordings(parent_task,created_at) WHERE parent_task IS NOT NULL;
CREATE TABLE IF NOT EXISTS recording_versions (
    recording_id uuid NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    revision int NOT NULL, saved_at timestamptz NOT NULL DEFAULT now(),
    events jsonb NOT NULL, report jsonb NOT NULL,
    PRIMARY KEY(recording_id,revision)
);
CREATE TABLE IF NOT EXISTS coach_turns (
    id uuid PRIMARY KEY, recording_id uuid NOT NULL REFERENCES recordings(id),
    created_at timestamptz NOT NULL DEFAULT now(), question text NOT NULL,
    answer jsonb NOT NULL, revision int NOT NULL
);
CREATE INDEX IF NOT EXISTS coach_history ON coach_turns(recording_id,created_at);
CREATE TABLE IF NOT EXISTS accounts (
    id uuid PRIMARY KEY, username text NOT NULL, username_key text UNIQUE NOT NULL,
    password_hash text NOT NULL, role text NOT NULL DEFAULT 'player' CHECK(role IN ('player','admin')),
    enabled boolean NOT NULL DEFAULT TRUE, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS login_sessions (
    token_hash bytea PRIMARY KEY, account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS login_expiry ON login_sessions(expires_at);
CREATE INDEX IF NOT EXISTS login_account ON login_sessions(account_id);
CREATE TABLE IF NOT EXISTS owner_setup (
    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK(singleton),
    code_hash bytea NOT NULL
);
ALTER TABLE recordings ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES accounts(id);
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES accounts(id);
ALTER TABLE training ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES accounts(id);
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES accounts(id);
CREATE INDEX IF NOT EXISTS owner_recordings ON recordings(owner_id,created_at);
CREATE INDEX IF NOT EXISTS owner_threads ON conversations(owner_id,updated_at);
CREATE INDEX IF NOT EXISTS owner_plans ON training(owner_id,created_at);
"""


def database_url():
    return os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)


async def codecs(conn):
    await conn.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)


async def connect_pool():
    ROOT.mkdir(parents=True, exist_ok=True)
    return await asyncpg.create_pool(database_url(), min_size=1, max_size=6, init=codecs)
