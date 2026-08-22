-- Runs once on first container init (as the POSTGRES_USER / admin role).
-- Creates the NON-SUPERUSER application role used by the API at runtime.
--
-- This is a hard requirement for the tenant Row-Level Security backstop:
-- PostgreSQL superusers (and, without FORCE, table owners) BYPASS RLS. The API
-- must therefore connect as this restricted role so RLS policies are enforced.
-- Migrations run as the admin role (which owns the tables); the app runs as this
-- role (which is subject to RLS).

CREATE ROLE voiceops_app LOGIN PASSWORD 'voiceops_app_local_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE;

GRANT USAGE ON SCHEMA public TO voiceops_app;

-- Grant DML on all objects the admin role creates later (i.e. via migrations).
ALTER DEFAULT PRIVILEGES FOR ROLE voiceops IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO voiceops_app;
ALTER DEFAULT PRIVILEGES FOR ROLE voiceops IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO voiceops_app;
