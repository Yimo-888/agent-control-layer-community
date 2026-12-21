-- Runs once, when the database volume is new. Creates the role the app logs in as.
-- The role owns nothing; `manage.py migrate` (run as the owner) grants it its rights.
\getenv role POSTGRES_APP_USER
\getenv password POSTGRES_APP_PASSWORD
CREATE ROLE :"role" LOGIN PASSWORD :'password';
