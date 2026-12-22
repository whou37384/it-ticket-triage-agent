"""Synthetic, strictly fictional seed data for Northstar Gadgets IT Support."""

from __future__ import annotations

EMPLOYEES: list[dict[str, str]] = [
    {
        "email": "alex.rivera@northstargadgets.example",
        "name": "Alex Rivera",
        "department": "Engineering",
        "role": "Backend Engineer",
        "location": "Austin, US",
        "device": "Linux Workstation (Ubuntu 24.04)",
        "sla_tier": "standard",
    },
    {
        "email": "priya.nair@northstargadgets.example",
        "name": "Priya Nair",
        "department": "Finance",
        "role": "Controller",
        "location": "Toronto, CA",
        "device": "MacBook Pro 14 (macOS 15)",
        "sla_tier": "priority",
    },
    {
        "email": "jordan.kim@northstargadgets.example",
        "name": "Jordan Kim",
        "department": "Operations",
        "role": "Site Reliability Lead",
        "location": "Dublin, IE",
        "device": "MacBook Pro 16 (macOS 15)",
        "sla_tier": "priority",
    },
    {
        "email": "sam.chen@northstargadgets.example",
        "name": "Sam Chen",
        "department": "Design",
        "role": "Product Designer",
        "location": "Singapore, SG",
        "device": "MacBook Air 15 (macOS 15)",
        "sla_tier": "standard",
    },
]

KNOWLEDGE_BASE: list[dict[str, str]] = [
    {
        "article_id": "KB-101",
        "category": "network_vpn",
        "title": "Troubleshooting CorpVPN Timeout and Error 408",
        "content": (
            "1. Confirm your local Wi-Fi has internet access outside VPN.\n"
            "2. Open CorpVPN client -> Settings -> Switch gateway from Auto to nearest region.\n"
            "3. Refresh SSO token by clicking Sign Out and signing back in with MFA.\n"
            "4. On macOS/Linux, clear stale DNS cache and restart the vpn-daemon service.\n"
            "5. If timeouts persist for more than 15 minutes across multiple users, escalate "
            "as a P1/P2 outage to netops-queue@northstargadgets.example."
        ),
    },
    {
        "article_id": "KB-102",
        "category": "identity_access",
        "title": "Resetting MFA Hardware Key or Authenticator App",
        "content": (
            "1. Employees with a backup security key can self-enroll at "
            "https://id.northstargadgets.example/mfa.\n"
            "2. If locked out completely, never share recovery codes over chat.\n"
            "3. Open an identity_access ticket; IAM Ops performs live video verification "
            "before issuing a temporary 24-hour bypass token.\n"
            "4. Requests for production admin or root roles ALWAYS require manager approval."
        ),
    },
    {
        "article_id": "KB-103",
        "category": "hardware",
        "title": "Laptop Battery Drain and Swollen Battery Replacement",
        "content": (
            "1. Check battery cycle count and top CPU consumers in Activity Monitor.\n"
            "2. For rapid drain without physical damage, reset SMC/power daemon and book "
            "a depot diagnostic (P3, 24h SLA).\n"
            "3. SAFETY: If the chassis is bulging or the battery appears swollen, instruct "
            "the employee to immediately power off, unplug the laptop, place it on a "
            "non-flammable surface, and escalate as P2 for express loaner dispatch."
        ),
    },
    {
        "article_id": "KB-104",
        "category": "software",
        "title": "Requesting Standard vs. Paid Software Licenses",
        "content": (
            "1. Pre-approved free tools (VS Code, Docker Desktop Community) are installed "
            "via the Self-Service App Catalog.\n"
            "2. Paid licenses (Figma Pro, JetBrains All Products) under $200/yr can be "
            "fulfilled by workplace-apps-queue after verifying department cost center.\n"
            "3. Enterprise-wide or admin-privileged plugins require manager approval."
        ),
    },
    {
        "article_id": "KB-105",
        "category": "outage",
        "title": "Major Incident (P1) Triage and Escalation Protocol",
        "content": (
            "A P1 incident affects critical production systems, blocks a whole department, "
            "or involves an active security compromise.\n"
            "1. Target SLA is 1 hour.\n"
            "2. Do NOT attempt automated destructive restarts or grant emergency admin access.\n"
            "3. Route to sre-oncall-queue@northstargadgets.example (or secops-queue for "
            "security) and trigger human-in-the-loop escalation approval immediately."
        ),
    },
    {
        "article_id": "KB-106",
        "category": "security",
        "title": "Suspected Phishing or Compromised Account Response",
        "content": (
            "1. Ask the user not to click links, download attachments, or reply.\n"
            "2. Forward the raw email headers to secops-queue@northstargadgets.example.\n"
            "3. If credentials were entered, classify as P1 security incident, require "
            "immediate human approval for forced session revocation, and advise the user "
            "to disconnect the laptop from the corporate network."
        ),
    },
]

INITIAL_TICKETS: list[dict[str, str | int]] = [
    {
        "ticket_id": "INC-1001",
        "title": "Monitor flickering when connected via USB-C dock",
        "description": "External 4K display flickers every few minutes at desk 3B.",
        "reporter": "sam.chen@northstargadgets.example",
        "category": "hardware",
        "severity": "P3",
        "status": "in_progress",
        "assignee": "endpoint-ops-queue@northstargadgets.example",
        "sla_hours": 24,
        "resolution_notes": "Ordered replacement USB-C cable for testing.",
    },
    {
        "ticket_id": "INC-1002",
        "title": "Cannot reach staging database over CorpVPN",
        "description": "Getting error 408 timeout when connecting from home fiber.",
        "reporter": "alex.rivera@northstargadgets.example",
        "category": "network_vpn",
        "severity": "P3",
        "status": "resolved",
        "assignee": "netops-queue@northstargadgets.example",
        "sla_hours": 24,
        "resolution_notes": "Switched VPN gateway to us-central and refreshed SSO token.",
    },
]
