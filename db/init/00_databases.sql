-- Local/dev bootstrap: database-per-service on one PostgreSQL server.
-- In Azure: one PostgreSQL Flexible Server (zone-redundant HA) hosting six databases,
-- each with its own least-privilege login (Entra ID auth for workload identities).
CREATE DATABASE users_db;
CREATE DATABASE policies_db;
CREATE DATABASE claims_db;
CREATE DATABASE payments_db;
CREATE DATABASE notifications_db;
CREATE DATABASE ai_db;
