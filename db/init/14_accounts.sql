-- Candidate and admin accounts, and their sign-in sessions.
--
-- Passwords are stored as Argon2id hashes (app/accounts.py), never in clear.
-- A session is an opaque random token kept in an HttpOnly cookie; only its
-- SHA-256 is stored, so a copy of this table does not let anyone sign in.
-- Signing out deletes the row, which ends the session at once (a signed
-- token such as a JWT would stay valid until it expires).

CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL   PRIMARY KEY,
    email         TEXT        NOT NULL,
    password_hash TEXT        NOT NULL,
    role          TEXT        NOT NULL DEFAULT 'candidate'
                  CHECK (role IN ('candidate', 'admin')),
    -- Interface language chosen by the user; NULL: follow the browser.
    language      TEXT        CHECK (language IN ('fr', 'en')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at TIMESTAMPTZ
);

-- One account per address, whatever its case ("Arij@x.tn" = "arij@x.tn").
CREATE UNIQUE INDEX IF NOT EXISTS users_email_key ON users (lower(email));

CREATE TABLE IF NOT EXISTS sessions (
    id           BIGSERIAL   PRIMARY KEY,
    user_id      BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash   BYTEA       NOT NULL UNIQUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);
CREATE INDEX IF NOT EXISTS sessions_expires_idx ON sessions (expires_at);
