from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class Priority(str, Enum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class TicketInput(BaseModel):
    submitter_name: Optional[str] = "IT Submitter"
    submitter: Optional[str] = "user@company.com"
    department: Optional[str] = "General"
    subject: str
    body: str


class TicketResult(BaseModel):
    ticket_id: str = Field(description="The unique ticket ID, e.g. TCK-A1B2C3")
    category: str = Field(description="Contextual IT category dynamically determined by AI (e.g. Hardware, Network, Security, Account Access, Cloud/SaaS, Infrastructure)")
    priority: Priority = Field(description="ITIL priority tier evaluated on Risk x Impact x Urgency: Critical (P1), High (P2), Medium (P3), Low (P4)")
    summary: str = Field(description="Concise 1-line executive summary of the core issue")
    recommended_action: str = Field(description="Actionable technical remediation plan and escalation procedure for IT technicians")
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0, description="Model confidence score between 0.0 and 1.0")
    draft_reply: str = Field(default="", description="Drafted customer-facing reply")
    cited_docs: List[str] = Field(default_factory=list, description="List of cited KB document paths")
    injection_flag: bool = Field(default=False, description="True if prompt injection was detected")
    processed_via: str = Field(default="", description="Processing backend identifier")
    model_name: str = Field(default="", description="Model identifier used for triage")
    prompt_version: str = Field(default="", description="Prompt template version used for triage")


class ResolutionInput(BaseModel):
    resolution_notes: Optional[str] = "Resolved by technician."


class MessageInput(BaseModel):
    body: str
    sender_role: str = "technician"
    is_internal_note: bool = False


PRIORITY_ORDER = {
    Priority.CRITICAL: 1,
    Priority.HIGH: 2,
    Priority.MEDIUM: 3,
    Priority.LOW: 4,
    "Critical": 1,
    "High": 2,
    "Medium": 3,
    "Low": 4,
}
