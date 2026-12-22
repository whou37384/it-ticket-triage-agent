"""Lightweight SQLite store for synthetic tickets, employees, and KB articles."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data.seed_data import EMPLOYEES, INITIAL_TICKETS, KNOWLEDGE_BASE

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class TicketStore:
    """Thread-safe (per-call connection) SQLite repository seeded with toy data."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS employees (
                    email TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    department TEXT NOT NULL,
                    role TEXT NOT NULL,
                    location TEXT NOT NULL,
                    device TEXT NOT NULL,
                    sla_tier TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS kb_articles (
                    article_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    reporter TEXT NOT NULL,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    assignee TEXT NOT NULL,
                    sla_hours INTEGER NOT NULL,
                    resolution_notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    ticket_id TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reviewer TEXT,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id)
                );
                """
            )

    def _seed_if_empty(self) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            emp_count = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
            if emp_count == 0:
                conn.executemany(
                    """
                    INSERT INTO employees (
                        email, name, department, role, location, device, sla_tier
                    )
                    VALUES (
                        :email, :name, :department, :role, :location, :device, :sla_tier
                    )
                    """,
                    EMPLOYEES,
                )
            kb_count = conn.execute("SELECT COUNT(*) FROM kb_articles").fetchone()[0]
            if kb_count == 0:
                conn.executemany(
                    """
                    INSERT INTO kb_articles (article_id, category, title, content)
                    VALUES (:article_id, :category, :title, :content)
                    """,
                    KNOWLEDGE_BASE,
                )
            ticket_count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
            if ticket_count == 0:
                for row in INITIAL_TICKETS:
                    conn.execute(
                        """
                        INSERT INTO tickets (
                            ticket_id, title, description, reporter, category, severity,
                            status, assignee, sla_hours, resolution_notes, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            row["ticket_id"],
                            row["title"],
                            row["description"],
                            row["reporter"],
                            row["category"],
                            row["severity"],
                            row["status"],
                            row["assignee"],
                            row["sla_hours"],
                            row["resolution_notes"],
                            now,
                            now,
                        ),
                    )

    def get_employee(self, email: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM employees WHERE lower(email) = lower(?)", (email.strip(),)
            ).fetchone()
            return dict(row) if row else None

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE upper(ticket_id) = upper(?)", (ticket_id.strip(),)
            ).fetchone()
            if not row:
                return None
            ticket = dict(row)
            approvals = conn.execute(
                "SELECT * FROM approvals WHERE ticket_id = ? ORDER BY created_at DESC",
                (ticket["ticket_id"],),
            ).fetchall()
            ticket["approvals"] = [dict(a) for a in approvals]
            return ticket

    def list_tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tickets WHERE status = ? ORDER BY updated_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM tickets ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]

    def list_tickets_by_reporter(self, email: str, limit: int = 5) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ticket_id, title, category, severity, status, updated_at
                FROM tickets
                WHERE lower(reporter) = lower(?)
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (email.strip(), limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def search_kb(
        self, query: str, category: str | None = None, limit: int = 3
    ) -> list[dict[str, Any]]:
        query_tokens = set(_TOKEN_RE.findall(query.lower()))
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT * FROM kb_articles WHERE lower(category) = lower(?)",
                    (category.strip(),),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM kb_articles").fetchall()

        scored: list[tuple[int, dict[str, Any]]] = []
        for row in rows:
            article = dict(row)
            title_tokens = set(_TOKEN_RE.findall(article["title"].lower()))
            body_tokens = set(_TOKEN_RE.findall(article["content"].lower()))
            score = len(query_tokens & title_tokens) * 3 + len(query_tokens & body_tokens)
            if score > 0 or not query_tokens:
                article["relevance_score"] = score
                scored.append((score, article))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:limit]]

    def _next_ticket_id(self, conn: sqlite3.Connection) -> str:
        rows = conn.execute("SELECT ticket_id FROM tickets").fetchall()
        max_num = 1000
        for row in rows:
            match = re.search(r"INC-(\d+)", row[0])
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"INC-{max_num + 1}"

    def upsert_ticket(
        self,
        *,
        ticket_id: str | None,
        title: str,
        description: str,
        reporter: str,
        category: str,
        severity: str,
        status: str,
        assignee: str,
        sla_hours: int,
        resolution_notes: str = "",
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            existing = None
            if ticket_id:
                existing = conn.execute(
                    "SELECT * FROM tickets WHERE upper(ticket_id) = upper(?)",
                    (ticket_id.strip(),),
                ).fetchone()

            if existing:
                resolved_id = existing["ticket_id"]
                conn.execute(
                    """
                    UPDATE tickets
                    SET title = ?, description = ?, category = ?, severity = ?, status = ?,
                        assignee = ?, sla_hours = ?, resolution_notes = ?, updated_at = ?
                    WHERE ticket_id = ?
                    """,
                    (
                        title or existing["title"],
                        description or existing["description"],
                        category,
                        severity,
                        status,
                        assignee,
                        sla_hours,
                        resolution_notes or existing["resolution_notes"],
                        now,
                        resolved_id,
                    ),
                )
            else:
                resolved_id = ticket_id.upper().strip() if ticket_id else self._next_ticket_id(conn)
                conn.execute(
                    """
                    INSERT INTO tickets (
                        ticket_id, title, description, reporter, category, severity,
                        status, assignee, sla_hours, resolution_notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        resolved_id,
                        title,
                        description,
                        reporter,
                        category,
                        severity,
                        status,
                        assignee,
                        sla_hours,
                        resolution_notes,
                        now,
                        now,
                    ),
                )
        result = self.get_ticket(resolved_id)
        assert result is not None
        return result

    def create_approval(self, ticket_id: str, severity: str, reason: str) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
            approval_id = f"APR-{count + 1:04d}"
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, ticket_id, severity, reason, status,
                    reviewer, comment, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', NULL, NULL, ?, ?)
                """,
                (approval_id, ticket_id, severity, reason, now, now),
            )
            conn.execute(
                (
                    "UPDATE tickets SET status = 'awaiting_approval', "
                    "updated_at = ? WHERE ticket_id = ?"
                ),
                (now, ticket_id),
            )
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
            ).fetchone()
            return dict(row)

    def resolve_latest_approval(
        self, ticket_id: str, *, approved: bool, reviewer: str, comment: str
    ) -> dict[str, Any] | None:
        now = datetime.now(UTC).isoformat()
        new_approval_status = "approved" if approved else "rejected"
        new_ticket_status = "in_progress" if approved else "rejected"
        with self._connect() as conn:
            pending = conn.execute(
                """
                SELECT * FROM approvals
                WHERE upper(ticket_id) = upper(?) AND status = 'pending'
                ORDER BY created_at DESC LIMIT 1
                """,
                (ticket_id.strip(),),
            ).fetchone()
            if not pending:
                return None
            conn.execute(
                """
                UPDATE approvals
                SET status = ?, reviewer = ?, comment = ?, updated_at = ?
                WHERE approval_id = ?
                """,
                (new_approval_status, reviewer, comment, now, pending["approval_id"]),
            )
            conn.execute(
                """
                UPDATE tickets
                SET status = ?,
                    resolution_notes = trim(resolution_notes || char(10) || ?),
                    updated_at = ?
                WHERE ticket_id = ?
                """,
                (
                    new_ticket_status,
                    f"Escalation {new_approval_status} by {reviewer}: {comment}".strip(),
                    now,
                    pending["ticket_id"],
                ),
            )
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ?", (pending["approval_id"],)
            ).fetchone()
            return dict(row)
