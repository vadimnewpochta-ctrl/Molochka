ALTER SYSTEM SET wal_level = 'replica';
ALTER SYSTEM SET archive_mode = 'on';
ALTER SYSTEM SET archive_timeout = '5min';
ALTER SYSTEM SET archive_command = 'cmd /c copy /Y "%p" "C:\Program Files\PostgreSQL\19\data\wal_archive\%f"';
SELECT pg_reload_conf();
