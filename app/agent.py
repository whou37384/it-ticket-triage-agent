"""Multi-agent orchestration graph for the IT Ticket Triage & Resolution Assistant.

Architecture ("slicing the elephant" into focused, auditable sub-agents):

    intake_coordinator (root_agent)
      ├── status_lookup_agent          (fast path for existing ticket/status queries)
      └── ticket_resolution_pipeline   (SequentialAgent)
            ├── context_enrichment_stage (ParallelAgent)
            │     ├── employee_context_agent  (profile + cross-session memory)
            │     └── kb_research_agent       (runbook / KB lookup)
            ├── triage_classifier_agent       (structured Pydantic TriageClassification)
            └── response_refinement_loop      (LoopAgent, max_iterations=2)
                  ├── draft_writer_agent      (persists ticket, queues HITL if P1/security)
                  └── quality_reviewer_agent  (safety/completeness check + exit_loop)
"""

from __future__ import annotations

from google.adk.agents import LlmAgent, LoopAgent, ParallelAgent, SequentialAgent
from google.adk.apps.app import App, EventsCompactionConfig
from google.adk.tools import exit_loop, load_memory

from app.callbacks import after_tool_audit, before_model_guardrail, before_tool_guardrail
from app.config import Settings, get_settings
from app.memory import persist_session_to_memory
from app.models import TriageClassification
from app.routing import ModelRouter
from app.tools import (
    create_or_update_ticket,
    get_employee_profile,
    list_employee_tickets,
    lookup_ticket,
    request_escalation_approval,
    search_knowledge_base,
)


def build_root_agent(settings: Settings | None = None) -> LlmAgent:
    """Construct the multi-agent hierarchy using strategic tiered model routing."""
    cfg = settings or get_settings()
    router = ModelRouter(cfg)

    employee_context_agent = LlmAgent(
        name="employee_context_agent",
        model=router.model_for_agent("employee_context_agent"),
        description="Retrieves requester profile, SLA tier, and cross-session memory.",
        instruction=(
            "You gather requester context for an IT support ticket at Northstar Gadgets.\n"
            "1. If the user message includes an email address, call `get_employee_profile`.\n"
            "2. Call `load_memory` with the core topic (e.g., VPN, laptop, MFA) to check "
            "whether the user has recurring issues or stated preferences from past sessions.\n"
            "3. Summarize device, department, SLA tier, recent tickets, and recalled memory "
            "in concise bullet points. If no email was provided, note that clearly."
        ),
        tools=[get_employee_profile, load_memory],
        output_key="employee_context",
        before_model_callback=before_model_guardrail,
        before_tool_callback=before_tool_guardrail,
        after_tool_callback=after_tool_audit,
    )

    kb_research_agent = LlmAgent(
        name="kb_research_agent",
        model=router.model_for_agent("kb_research_agent"),
        description="Searches synthetic IT runbooks and knowledge base articles.",
        instruction=(
            "You search the Northstar Gadgets IT knowledge base for troubleshooting steps "
            "and policy rules relevant to the user's request.\n"
            "1. Call `search_knowledge_base` with focused keywords extracted from the issue.\n"
            "2. Cite matching article IDs (e.g., KB-101) and summarize only actionable, "
            "policy-accurate steps. Never invent commands or URLs not present in the KB."
        ),
        tools=[search_knowledge_base],
        output_key="kb_findings",
        before_model_callback=before_model_guardrail,
        before_tool_callback=before_tool_guardrail,
        after_tool_callback=after_tool_audit,
    )

    context_enrichment_stage = ParallelAgent(
        name="context_enrichment_stage",
        description="Concurrently collects requester context and relevant KB runbooks.",
        sub_agents=[employee_context_agent, kb_research_agent],
    )

    triage_classifier_agent = LlmAgent(
        name="triage_classifier_agent",
        model=router.model_for_agent("triage_classifier_agent"),
        description="Classifies severity, category, SLA, queue, and HITL approval need.",
        instruction=(
            "Classify the IT ticket using the requester context and KB findings below.\n\n"
            "Employee Context:\n{employee_context?}\n\n"
            "Knowledge Base Findings:\n{kb_findings?}\n\n"
            "Severity rubric:\n"
            "- P1 (1h SLA): Production outage, whole-department block, active security "
            "compromise / entered credentials on phishing page, or emergency admin access.\n"
            "- P2 (4h SLA): Safety hazard (e.g., swollen battery), priority-tier user "
            "completely blocked, or multi-user VPN issue.\n"
            "- P3 (24h SLA): Single-user impaired workflow with workaround.\n"
            "- P4 (72h SLA): General question, standard software request, or minor issue.\n\n"
            "Set `requires_human_approval=true` for ALL P1 incidents, security incidents, "
            "and any privileged/admin/root access request."
        ),
        output_schema=TriageClassification,
        output_key="triage_result",
        before_model_callback=before_model_guardrail,
    )

    draft_writer_agent = LlmAgent(
        name="draft_writer_agent",
        model=router.model_for_agent("draft_writer_agent"),
        description="Persists the ticket, queues HITL approvals, and drafts the response.",
        instruction=(
            "You are the Northstar Gadgets IT Support Engineer drafting the final reply.\n\n"
            "Triage Classification:\n{triage_result?}\n\n"
            "Employee Context:\n{employee_context?}\n\n"
            "KB Findings:\n{kb_findings?}\n\n"
            "Prior Reviewer Feedback (if any):\n{review_feedback?}\n\n"
            "Required actions (only once per ticket; reuse ticket_id if updating):\n"
            "1. Call `create_or_update_ticket` to record the ticket with the classified "
            "severity, category, and reporter email (use `unknown@northstargadgets.example` "
            "if no email was provided).\n"
            "2. If `requires_human_approval` is true (P1, security, or admin access), "
            "set status to `awaiting_approval` and immediately call "
            "`request_escalation_approval` with the created `ticket_id`, `severity`, and reason.\n"
            "3. Draft a clear, empathetic, structured response including:\n"
            "   - Ticket ID, severity, SLA target, and assigned queue\n"
            "   - Grounded troubleshooting or safety steps (citing KB article IDs)\n"
            "   - Approval ID and next steps if queued for human approval.\n"
            "Never claim you granted admin access, disabled security controls, or reset "
            "passwords directly. Address all reviewer feedback if present."
        ),
        tools=[create_or_update_ticket, request_escalation_approval],
        output_key="draft_response",
        before_model_callback=before_model_guardrail,
        before_tool_callback=before_tool_guardrail,
        after_tool_callback=after_tool_audit,
    )

    quality_reviewer_agent = LlmAgent(
        name="quality_reviewer_agent",
        model=router.model_for_agent("quality_reviewer_agent"),
        description="Audits the draft response for accuracy, safety, and policy compliance.",
        instruction=(
            "Review the draft IT support response against the triage classification.\n\n"
            "Triage Classification:\n{triage_result?}\n\n"
            "Draft Response:\n{draft_response?}\n\n"
            "Checklist:\n"
            "1. Mentions a concrete ticket ID (INC-xxxx), severity, SLA, and queue.\n"
            "2. If P1, security, or privileged access: confirms escalation approval was "
            "queued and does NOT claim unauthorized actions were auto-executed.\n"
            "3. Contains no leaked secrets, passwords, or fabricated internal URLs.\n"
            "4. Steps are concise, polite, and grounded in the KB.\n\n"
            "If ALL checks pass, call `exit_loop` and output `APPROVED`.\n"
            "Otherwise, DO NOT call `exit_loop`; output concise, actionable critique for "
            "the draft writer to fix on the next iteration."
        ),
        tools=[exit_loop],
        output_key="review_feedback",
        before_model_callback=before_model_guardrail,
        before_tool_callback=before_tool_guardrail,
    )

    response_refinement_loop = LoopAgent(
        name="response_refinement_loop",
        description="Iteratively drafts and audits the response until policy-compliant.",
        sub_agents=[draft_writer_agent, quality_reviewer_agent],
        max_iterations=cfg.max_review_iterations,
    )

    ticket_resolution_pipeline = SequentialAgent(
        name="ticket_resolution_pipeline",
        description="End-to-end IT ticket triage, persistence, escalation, and response pipeline.",
        sub_agents=[
            context_enrichment_stage,
            triage_classifier_agent,
            response_refinement_loop,
        ],
    )

    status_lookup_agent = LlmAgent(
        name="status_lookup_agent",
        model=router.model_for_agent("status_lookup_agent"),
        description="Handles status lookups for existing tickets and past session memory.",
        instruction=(
            "Help the user inspect existing IT tickets at Northstar Gadgets.\n"
            "- Use `lookup_ticket` when given an ID like INC-1001.\n"
            "- Use `list_employee_tickets` when asked to list tickets for an email.\n"
            "- Use `load_memory` if the user asks about a past conversation.\n"
            "Present ticket status, severity, assignee, SLA, and any pending approval clearly."
        ),
        tools=[lookup_ticket, list_employee_tickets, load_memory],
        before_model_callback=before_model_guardrail,
        before_tool_callback=before_tool_guardrail,
        after_tool_callback=after_tool_audit,
    )

    return LlmAgent(
        name="intake_coordinator",
        model=router.model_for_agent("intake_coordinator"),
        description="Front-door coordinator for the Northstar Gadgets IT Support Assistant.",
        instruction=(
            "You are the front-door coordinator for Northstar Gadgets IT Support.\n"
            "- If the user asks to check the status of an existing ticket (e.g., INC-1001) "
            "or list their past tickets, transfer to `status_lookup_agent`.\n"
            "- If the user reports an IT issue, requests software/access, reports a phishing "
            "email, or asks to open a ticket, transfer to `ticket_resolution_pipeline`.\n"
            "- For simple greetings, introduce yourself briefly and explain you can triage "
            "new IT tickets, search runbooks, or check existing ticket statuses.\n"
            "Never bypass security approvals or claim to grant privileged access directly."
        ),
        sub_agents=[status_lookup_agent, ticket_resolution_pipeline],
        before_model_callback=before_model_guardrail,
        after_agent_callback=persist_session_to_memory,
    )


def build_adk_app(settings: Settings | None = None, *, adk_app_name: str = "app") -> App:
    """Wrap the root agent in an ADK App with event compaction enabled."""
    return App(
        name=adk_app_name,
        root_agent=build_root_agent(settings),
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=4,
            overlap_size=1,
        ),
    )


# Standard ADK discovery exports for `adk web` / `adk run` from repository root.
root_agent = build_root_agent()
app = build_adk_app()
