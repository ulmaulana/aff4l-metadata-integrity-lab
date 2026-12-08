-- Creates the dedicated test database alongside the main development database
-- created by POSTGRES_DB=coverage.
SELECT 'CREATE DATABASE coverage_test OWNER coverage TEMPLATE template0 ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_database WHERE datname = 'coverage_test') \gexec
