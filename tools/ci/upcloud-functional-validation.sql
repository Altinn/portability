\set ON_ERROR_STOP on
BEGIN READ ONLY;
SELECT 'DB_IDENTITY_OK=' || (current_database()='correspondence' AND current_user='correspondence_app')::int;
SELECT 'DB_TLS_OK=' || coalesce((SELECT ssl::int FROM pg_stat_ssl WHERE pid=pg_backend_pid()),0);
SELECT 'DB_TLS_VERSION=' || coalesce((SELECT version FROM pg_stat_ssl WHERE pid=pg_backend_pid()),'unknown');
SELECT 'DB_REQUIRED_EXTENSIONS=' || count(*) FROM pg_extension WHERE extname IN ('uuid-ossp','hstore','pg_stat_statements','pgaudit');
SELECT 'DB_OTHER_ROLE_SESSIONS=' || count(*) FROM pg_stat_activity WHERE usename=current_user AND datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend';
SELECT 'DB_APP_OWNED_SCHEMAS=' || count(*) FROM pg_namespace WHERE nspowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) AND nspname NOT LIKE 'pg_%' AND nspname<>'information_schema';
SELECT 'DB_APP_OWNED_TABLES=' || count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind IN ('r','p') AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) AND n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND lower(n.nspname)<>'hangfire' AND c.relname<>'__EFMigrationsHistory' AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e');
SELECT 'DB_HANGFIRE_TABLES=' || count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind IN ('r','p') AND lower(n.nspname)='hangfire';
SELECT 'DB_EF_HISTORY_TABLES=' || count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind IN ('r','p') AND c.relname='__EFMigrationsHistory' AND n.nspname NOT LIKE 'pg_%' AND has_table_privilege(c.oid,'SELECT');
SELECT format('SELECT ''DB_EF_HISTORY_ROWS='' || count(*) FROM %I.%I', n.nspname,c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind IN ('r','p') AND c.relname='__EFMigrationsHistory' AND n.nspname NOT LIKE 'pg_%' AND has_table_privilege(c.oid,'SELECT') ORDER BY n.nspname \gexec
ROLLBACK;
