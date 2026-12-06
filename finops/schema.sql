-- FinOps reconciliation database
-- All money is stored as INTEGER kobo (1 naira = 100 kobo). Never floats.

PRAGMA foreign_keys = ON;

CREATE TABLE merchants (
    id                 TEXT PRIMARY KEY,          -- e.g. M001
    name               TEXT NOT NULL,
    email              TEXT NOT NULL,
    fee_bps            INTEGER NOT NULL,          -- fee in basis points: 150 = 1.5%
    fee_cap_kobo       INTEGER NOT NULL,          -- max fee per transaction
    settlement_account TEXT NOT NULL,             -- masked, e.g. ****4821
    status             TEXT NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'suspended'))
);

CREATE TABLE transactions (
    id           TEXT PRIMARY KEY,                -- e.g. TXN-000123
    merchant_id  TEXT NOT NULL REFERENCES merchants(id),
    reference    TEXT NOT NULL UNIQUE,            -- customer-facing payment reference
    amount_kobo  INTEGER NOT NULL CHECK (amount_kobo > 0),
    currency     TEXT NOT NULL DEFAULT 'NGN',
    channel      TEXT NOT NULL CHECK (channel IN ('card', 'bank_transfer', 'ussd')),
    status       TEXT NOT NULL CHECK (status IN ('successful', 'failed', 'reversed')),
    created_at   TEXT NOT NULL                    -- ISO 8601 UTC, e.g. 2026-12-05T14:03:22Z
);

-- One settlement = one payout to one merchant for one business day.
CREATE TABLE settlements (
    id               TEXT PRIMARY KEY,            -- e.g. STL-M001-20261205
    merchant_id      TEXT NOT NULL REFERENCES merchants(id),
    business_date    TEXT NOT NULL,               -- the day of transactions it covers (YYYY-MM-DD)
    gross_kobo       INTEGER NOT NULL,            -- what the processor says it settled (before fees)
    fee_kobo         INTEGER NOT NULL,
    net_kobo         INTEGER NOT NULL,            -- gross - fee, as recorded
    amount_paid_kobo INTEGER,                     -- what actually hit the bank; NULL if not paid
    status           TEXT NOT NULL CHECK (status IN ('pending', 'paid', 'failed')),
    paid_at          TEXT,
    UNIQUE (merchant_id, business_date)
);

-- Which transactions a settlement claims to include.
-- No UNIQUE on transaction_id on purpose: real systems get duplicates, and we want to catch them.
CREATE TABLE settlement_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id  TEXT NOT NULL REFERENCES settlements(id),
    transaction_id TEXT NOT NULL REFERENCES transactions(id),
    amount_kobo    INTEGER NOT NULL,
    fee_kobo       INTEGER NOT NULL
);

-- Used in Phase 7: the only table the agent will ever be allowed to write to.
CREATE TABLE exception_cases (
    id           TEXT PRIMARY KEY,
    merchant_id  TEXT REFERENCES merchants(id),
    category     TEXT NOT NULL,
    summary      TEXT NOT NULL,
    amount_kobo  INTEGER,
    status       TEXT NOT NULL CHECK (status IN ('pending_approval', 'open', 'rejected', 'closed')),
    created_by   TEXT NOT NULL,
    approved_by  TEXT,
    created_at   TEXT NOT NULL
);

CREATE INDEX idx_txn_merchant_date ON transactions (merchant_id, created_at);
CREATE INDEX idx_items_txn ON settlement_items (transaction_id);