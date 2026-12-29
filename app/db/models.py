import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Column, String, Text, Float, Integer, Boolean, DateTime, ForeignKey, Enum as SQLEnum, JSON, Index, event
)
from sqlalchemy.orm import relationship
import enum

from app.db.session import Base

DEFAULT_ORG_ID = "org-default"

def generate_uuid():
    return str(uuid.uuid4())

def utc_now():
    return datetime.now(timezone.utc)

class ConfidenceLevel(str, enum.Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"
    UNVERIFIED = "Unverified"

class VerificationStatus(str, enum.Enum):
    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"
    CONTRADICTED = "CONTRADICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"

class EvidenceType(str, enum.Enum):
    OBSERVED_FACT = "[OF]"       # Observed Fact
    DERIVED_METRIC = "[DM]"      # Derived Metric
    MODEL_INFERENCE = "[MI]"     # Model Inference
    ASSUMPTION = "[AS]"          # Assumption
    USER_CLAIM = "[UC]"          # User-Provided Claim

class CostStatus(str, enum.Enum):
    MEASURED = "MEASURED"
    ESTIMATED = "ESTIMATED"
    UNKNOWN = "UNKNOWN"
    NOT_ESTABLISHED = "NOT_ESTABLISHED"

class InterventionDetectionMethod(str, enum.Enum):
    OBSERVED_TELEMETRY = "OBSERVED_TELEMETRY"
    WORKFLOW_STATE = "WORKFLOW_STATE"
    APPLICATION_EVENT = "APPLICATION_EVENT"
    INFERRED_HEURISTIC_LATENCY = "INFERRED_HEURISTIC_LATENCY"

class Organization(Base):
    """Top-level multi-tenant organization boundary."""

    __tablename__ = "organizations"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False)
    slug = Column(String(128), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    companies = relationship("Company", back_populates="organization")
    projects = relationship("Project", back_populates="organization")
    api_keys = relationship("TenantApiKey", back_populates="organization")


class Tenant(Base):
    __tablename__ = "tenants"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=utc_now)
    
    companies = relationship("Company", back_populates="tenant", cascade="all, delete-orphan")
    api_keys = relationship("TenantApiKey", back_populates="tenant", cascade="all, delete-orphan")

class Company(Base):
    __tablename__ = "companies"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    tenant_id = Column(String(36), ForeignKey("tenants.id"), nullable=False)
    name = Column(String(255), nullable=False)
    domain = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    
    organization = relationship("Organization", back_populates="companies")
    tenant = relationship("Tenant", back_populates="companies")
    agents = relationship("Agent", back_populates="company", cascade="all, delete-orphan")
    workflows = relationship("Workflow", back_populates="company", cascade="all, delete-orphan")
    traces = relationship("Trace", back_populates="company", cascade="all, delete-orphan")
    claims = relationship("Claim", back_populates="company", cascade="all, delete-orphan")
    reports = relationship("Report", back_populates="company", cascade="all, delete-orphan")
    api_keys = relationship("TenantApiKey", back_populates="company", cascade="all, delete-orphan")

class DataSource(Base):
    __tablename__ = "data_sources"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    name = Column(String(255), nullable=False)
    source_type = Column(String(50), nullable=False)
    status = Column(String(50), default="active")
    created_at = Column(DateTime, default=utc_now)

class Service(Base):
    __tablename__ = "services"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    name = Column(String(255), nullable=False)
    environment = Column(String(50), default="production")
    created_at = Column(DateTime, default=utc_now)

class ModelProvider(Base):
    __tablename__ = "model_providers"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False, unique=True)
    is_external = Column(Boolean, default=True)

class Model(Base):
    __tablename__ = "models"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    provider_id = Column(String(36), ForeignKey("model_providers.id"), nullable=False)
    name = Column(String(255), nullable=False)
    prompt_cost_per_1k = Column(Float, default=0.0)
    completion_cost_per_1k = Column(Float, default=0.0)

class Agent(Base):
    __tablename__ = "agents"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    name = Column(String(255), nullable=False)
    role = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    framework = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    
    company = relationship("Company", back_populates="agents")
    spans = relationship("Span", back_populates="agent")

class Workflow(Base):
    __tablename__ = "workflows"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    
    company = relationship("Company", back_populates="workflows")
    traces = relationship("Trace", back_populates="workflow")

class Trace(Base):
    __tablename__ = "traces"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    workflow_id = Column(String(36), ForeignKey("workflows.id"), nullable=True)
    name = Column(String(255), nullable=False)
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    duration_ms = Column(Float, nullable=False)
    status_code = Column(String(50), default="OK")
    has_human_intervention = Column(Boolean, default=False)
    total_cost = Column(Float, default=0.0)
    has_unpriced_model = Column(Boolean, default=False)
    provenance_hash = Column(String(64), nullable=True) # SHA-256 digest of original trace payload
    
    company = relationship("Company", back_populates="traces")
    workflow = relationship("Workflow", back_populates="traces")
    spans = relationship("Span", back_populates="trace", cascade="all, delete-orphan")
    cost_events = relationship("CostEvent", back_populates="trace", cascade="all, delete-orphan")

class Span(Base):
    __tablename__ = "spans"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    trace_id = Column(String(36), ForeignKey("traces.id"), nullable=False)
    parent_span_id = Column(String(36), nullable=True)
    agent_id = Column(String(36), ForeignKey("agents.id"), nullable=True)
    name = Column(String(255), nullable=False)
    span_kind = Column(String(50), nullable=False) # agent, llm, tool, evaluation, human
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    duration_ms = Column(Float, nullable=False)
    
    # GenAI Semantic Conventions
    gen_ai_system = Column(String(100), nullable=True)
    gen_ai_model = Column(String(100), nullable=True)
    gen_ai_prompt_tokens = Column(Integer, default=0)
    gen_ai_completion_tokens = Column(Integer, default=0)
    
    # Tool & Execution Execution
    tool_name = Column(String(100), nullable=True)
    is_error = Column(Boolean, default=False)
    error_message = Column(Text, nullable=True)
    
    # Human Intervention indicators
    is_human_intervention = Column(Boolean, default=False)
    human_action_type = Column(String(100), nullable=True)
    human_reaction_time_ms = Column(Float, nullable=True)
    detection_method = Column(SQLEnum(InterventionDetectionMethod), default=InterventionDetectionMethod.OBSERVED_TELEMETRY)
    
    # Cost
    cost = Column(Float, default=0.0)
    cost_status = Column(SQLEnum(CostStatus), default=CostStatus.MEASURED)
    
    attributes_json = Column(JSON, nullable=True)
    
    trace = relationship("Trace", back_populates="spans")
    agent = relationship("Agent", back_populates="spans")

class HumanIntervention(Base):
    __tablename__ = "human_interventions"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    trace_id = Column(String(36), ForeignKey("traces.id"), nullable=False)
    span_id = Column(String(36), ForeignKey("spans.id"), nullable=False)
    intervention_type = Column(String(50), nullable=False)
    reaction_time_seconds = Column(Float, nullable=False)
    detected_via = Column(SQLEnum(InterventionDetectionMethod), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    trace = relationship("Trace")
    span = relationship("Span", backref="human_interventions")

class CostEvent(Base):
    __tablename__ = "cost_events"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    trace_id = Column(String(36), ForeignKey("traces.id"), nullable=False)
    span_id = Column(String(36), ForeignKey("spans.id"), nullable=True)
    cost_category = Column(String(50), nullable=False) # inference, evaluation, tool, search
    provider_name = Column(String(100), nullable=False)
    model_name = Column(String(100), nullable=True)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    cost_usd = Column(Float, nullable=False)
    cost_status = Column(SQLEnum(CostStatus), default=CostStatus.MEASURED)
    created_at = Column(DateTime, default=utc_now)
    
    trace = relationship("Trace", back_populates="cost_events")
    span = relationship("Span", backref="cost_events")

class Claim(Base):
    __tablename__ = "claims"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    category = Column(String(100), nullable=False) # autonomy, economics, dependency, evaluation
    claim_text = Column(Text, nullable=False)
    source = Column(String(255), nullable=False)
    target_value = Column(String(255), nullable=True)
    observed_value = Column(String(255), nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), default=VerificationStatus.INSUFFICIENT_EVIDENCE)
    verification_reason = Column(Text, nullable=True)
    confidence = Column(SQLEnum(ConfidenceLevel), default=ConfidenceLevel.UNVERIFIED)
    created_at = Column(DateTime, default=utc_now)
    
    company = relationship("Company", back_populates="claims")
    evidence_records = relationship("EvidenceRecord", back_populates="claim", cascade="all, delete-orphan")

class EvidenceRecord(Base):
    __tablename__ = "evidence_records"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    claim_id = Column(String(36), ForeignKey("claims.id"), nullable=True)
    evidence_code = Column(String(50), nullable=False)
    evidence_type = Column(SQLEnum(EvidenceType), nullable=False)
    confidence = Column(SQLEnum(ConfidenceLevel), nullable=False)
    claim_summary = Column(Text, nullable=False)
    observed_fact = Column(Text, nullable=False)
    derived_metric_summary = Column(Text, nullable=True)
    inference_summary = Column(Text, nullable=True)
    verification_status = Column(SQLEnum(VerificationStatus), nullable=True)
    data_source_description = Column(Text, nullable=False)
    sample_size = Column(Integer, default=0)
    verification_method = Column(Text, nullable=False)
    observation_window = Column(String(255), nullable=True)
    pricing_version = Column(String(100), default="v2026_09")
    limitations = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    
    claim = relationship("Claim", back_populates="evidence_records")

class DependencyRisk(Base):
    __tablename__ = "dependency_risks"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    provider_name = Column(String(100), nullable=False)
    traffic_share = Column(Float, nullable=False)
    cost_share = Column(Float, nullable=False)
    risk_level = Column(String(50), nullable=False)
    description = Column(Text, nullable=False)

class Report(Base):
    __tablename__ = "reports"
    
    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False)
    assessment_id = Column(String(36), ForeignKey("assessments.id"), nullable=True)
    title = Column(String(255), nullable=False)
    report_type = Column(String(100), default="technical_due_diligence")
    summary_json = Column(JSON, nullable=True)
    pdf_path = Column(String(512), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    
    company = relationship("Company", back_populates="reports")
    assessment = relationship("Assessment", back_populates="reports")

class PayloadProvenance(Base):
    """
    Immutable cryptographic provenance record for every ingested OTLP payload.
    Calculates SHA-256 digest of exact raw request bytes before transformation.
    """
    __tablename__ = "payload_provenance"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    payload_hash = Column(String(64), nullable=False, index=True)
    company_id = Column(String(36), nullable=True, index=True)
    content_type = Column(String(100), nullable=False, default="application/json")
    byte_size = Column(Integer, nullable=False, default=0)
    format = Column(String(50), nullable=False, default="otlp_http_json")
    normalization_version = Column(String(50), nullable=False, default="v1.28.0")
    trace_count = Column(Integer, default=0)
    span_count = Column(Integer, default=0)
    redacted_field_count = Column(Integer, default=0, nullable=False)
    redaction_categories = Column(JSON, nullable=True)
    status = Column(String(50), nullable=False, default="SUCCESS") # SUCCESS, PARTIAL, FAILED
    error_message = Column(Text, nullable=True)
    received_at = Column(DateTime, default=utc_now)


class TenantApiKey(Base):
    """
    API key entity enforcing authenticated tenant/company boundaries.
    Never stores plaintext API keys; only stores SHA-256 key_hash and non-sensitive key_prefix.
    """
    __tablename__ = "tenant_api_keys"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    key_hash = Column(String(64), nullable=False, unique=True, index=True)
    key_prefix = Column(String(16), nullable=False, index=True)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    tenant_id = Column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=True, index=True)
    name = Column(String(255), nullable=False, default="Default API Key")
    role = Column(String(32), nullable=False, default="Admin", index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    allowed_scopes = Column(String(255), default="evidence:read,evidence:write", nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    expires_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)

    organization = relationship("Organization", back_populates="api_keys")
    tenant = relationship("Tenant", back_populates="api_keys")
    company = relationship("Company", back_populates="api_keys")


class DurableEvidenceRecord(Base):
    """
    Durable relational storage for Normalized Evidence Records.
    Enables UnifiedEvidenceRegistry to survive process restarts, maintain
    historical telemetry, and prevent duplicate registration races.
    """
    __tablename__ = "durable_evidence_records"

    evidence_id = Column(String(128), primary_key=True)
    company_id = Column(String(64), nullable=False, index=True)
    source_type = Column(String(20), nullable=False, index=True)
    adapter_id = Column(String(100), nullable=False)
    adapter_version = Column(String(50), nullable=False)
    provenance_hash = Column(String(64), nullable=False, index=True)
    trace_id = Column(String(128), nullable=False, index=True)
    span_id = Column(String(128), nullable=False)
    parent_span_id = Column(String(128), nullable=True)
    name = Column(String(255), nullable=False)
    event_timestamp_utc = Column(DateTime, nullable=False, index=True)
    ingested_at_utc = Column(DateTime, default=utc_now, nullable=False)
    trust_level = Column(String(20), nullable=False)
    epistemic_tag = Column(String(50), nullable=False)
    status = Column(String(50), nullable=False)
    conflict_details = Column(JSON, nullable=True)
    span_json = Column(JSON, nullable=False)
    envelope_json = Column(JSON, nullable=False)

    __table_args__ = (
        Index("ix_durable_evidence_lookup", "company_id", "source_type", "trace_id", "span_id"),
        Index("ix_durable_evidence_company_time", "company_id", "event_timestamp_utc"),
    )

    def to_evidence_record(self):
        from app.adapters.registry import EvidenceRecord, SourceType, EvidenceStatus
        from app.epistemic.tags import TrustLevel, EpistemicTag
        from app.adapters.base import ProvenanceEnvelope
        from app.ingestion.schema import NormalizedSpan

        span = NormalizedSpan.from_dict(self.span_json)
        envelope = ProvenanceEnvelope.from_dict(self.envelope_json)

        ev_dt = self.event_timestamp_utc
        if ev_dt and not ev_dt.tzinfo:
            ev_dt = ev_dt.replace(tzinfo=timezone.utc)

        ing_dt = self.ingested_at_utc
        if ing_dt and not ing_dt.tzinfo:
            ing_dt = ing_dt.replace(tzinfo=timezone.utc)

        return EvidenceRecord(
            evidence_id=self.evidence_id,
            source_type=SourceType(self.source_type),
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            company_id=self.company_id,
            provenance_hash=self.provenance_hash,
            trace_id=self.trace_id,
            span_id=self.span_id,
            parent_span_id=self.parent_span_id,
            name=self.name,
            event_timestamp_utc=ev_dt,
            ingested_at_utc=ing_dt,
            trust_level=TrustLevel(self.trust_level),
            epistemic_tag=EpistemicTag(self.epistemic_tag),
            status=EvidenceStatus(self.status),
            span=span,
            envelope=envelope,
            conflict_details=self.conflict_details,
        )


# ==============================================================================
# PHASE 9: PROJECT LIFECYCLE & WORKFLOW MODELS
# ==============================================================================

class Project(Base):
    """
    Core organizational unit for technical due diligence assessments.
    Binds an evaluation scope, target system metadata, and objectives
    to an underlying target Company without duplicate data stores.
    """
    __tablename__ = "projects"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    tenant_id = Column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    target_system = Column(String(255), nullable=True)
    target_type = Column(String(100), default="autonomous_agent", nullable=False)
    framework = Column(String(100), nullable=True)
    assessment_scope = Column(Text, nullable=True)
    evaluation_objective = Column(Text, nullable=True)
    status = Column(String(50), default="ACTIVE", nullable=False)  # ACTIVE, ARCHIVED, DRAFT
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    organization = relationship("Organization", back_populates="projects")
    tenant = relationship("Tenant", backref="projects")
    company = relationship("Company", backref="projects")
    assessments = relationship("Assessment", back_populates="project", cascade="all, delete-orphan")
    ingestion_jobs = relationship("IngestionJob", back_populates="project", cascade="all, delete-orphan")
    activities = relationship("ProjectActivity", back_populates="project", cascade="all, delete-orphan")


class ProjectActivity(Base):
    """
    Immutable audit timeline tracking project lifecycle actions.
    """
    __tablename__ = "project_activities"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    project_id = Column(String(36), ForeignKey("projects.id"), nullable=False, index=True)
    activity_type = Column(String(100), nullable=False)  # PROJECT_CREATED, TELEMETRY_INGESTED, ASSESSMENT_RUN, REPORT_GENERATED, PROJECT_UPDATED, PROJECT_ARCHIVED
    description = Column(Text, nullable=False)
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    project = relationship("Project", back_populates="activities")


class Assessment(Base):
    """
    Execution run of the diligence analysis pipeline against an evidence base.
    Preserves execution state, timestamps, findings, and engine results.
    """
    __tablename__ = "assessments"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    project_id = Column(String(36), ForeignKey("projects.id"), nullable=False, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False, index=True)
    name = Column(String(255), nullable=True, default="Comprehensive Diligence Assessment")
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING, RUNNING, COMPLETED, PARTIALLY_COMPLETED, FAILED, CANCELLED
    trigger_type = Column(String(50), default="MANUAL", nullable=True)
    overall_risk_score = Column(Float, nullable=True)
    autonomy_score = Column(Float, nullable=True)
    summary_verdict = Column(String(50), nullable=True)
    selected_engines = Column(JSON, nullable=True)
    engines_executed = Column(JSON, nullable=True)
    summary_findings = Column(JSON, nullable=True)  # synthesized red/yellow flags, deal verdict, confidence
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    project = relationship("Project", back_populates="assessments")
    company = relationship("Company", backref="assessments")
    engine_executions = relationship("AssessmentEngineExecution", back_populates="assessment", cascade="all, delete-orphan")
    findings = relationship("Finding", back_populates="assessment", cascade="all, delete-orphan")
    reports = relationship("Report", back_populates="assessment")


class AssessmentEngineExecution(Base):
    """
    Execution state, duration, and persisted JSON result for an individual engine.
    """
    __tablename__ = "assessment_engine_executions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    assessment_id = Column(String(36), ForeignKey("assessments.id"), nullable=False, index=True)
    engine_key = Column(String(50), nullable=False)  # claims, autonomy, economics, dependencies, aibom, evidence, security, defensibility, stress_test, comparison
    engine_name = Column(String(100), nullable=False)
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING, RUNNING, COMPLETED, FAILED, SKIPPED
    duration_ms = Column(Float, default=0.0)
    result_json = Column(JSON, nullable=True)
    error_details = Column(Text, nullable=True)
    evidence_count = Column(Integer, default=0)
    executed_at = Column(DateTime, default=utc_now, nullable=False)

    assessment = relationship("Assessment", back_populates="engine_executions")


class Finding(Base):
    """
    Structured risk, integrity, or compliance finding extracted from engine results.
    """
    __tablename__ = "findings"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    assessment_id = Column(String(36), ForeignKey("assessments.id"), nullable=False, index=True)
    project_id = Column(String(36), ForeignKey("projects.id"), nullable=False, index=True)
    engine_key = Column(String(50), nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    severity = Column(String(50), nullable=False)  # CRITICAL, HIGH, MEDIUM, LOW, INFO
    confidence = Column(String(50), default="Calculated")
    evidence_references = Column(JSON, nullable=True)
    recommendation = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    assessment = relationship("Assessment", back_populates="findings")
    project = relationship("Project", backref="findings")


class IngestionJob(Base):
    """
    Durable record tracking file upload jobs, format validation, and batch statuses.
    """
    __tablename__ = "ingestion_jobs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    project_id = Column(String(36), ForeignKey("projects.id"), nullable=True, index=True)
    company_id = Column(String(36), ForeignKey("companies.id"), nullable=False, index=True)
    filename = Column(String(255), nullable=True)
    file_size_bytes = Column(Integer, default=0)
    format = Column(String(50), default="otlp_json", nullable=False)
    payload_hash = Column(String(64), nullable=True)
    status = Column(String(50), default="PROCESSING", nullable=False)  # SUCCESS, FAILED, PARTIAL, DUPLICATE
    traces_count = Column(Integer, default=0)
    spans_count = Column(Integer, default=0)
    redacted_field_count = Column(Integer, default=0, nullable=False)
    redaction_categories = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    project = relationship("Project", back_populates="ingestion_jobs")
    company = relationship("Company", backref="ingestion_jobs")


class AuditLog(Base):
    """
    Append-only immutable security and compliance audit trail.
    Updates and deletes are blocked at the ORM event layer.
    """

    __tablename__ = "audit_logs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    org_id = Column(String(36), ForeignKey("organizations.id"), nullable=False, default=DEFAULT_ORG_ID, index=True)
    actor_id = Column(String(128), nullable=False, index=True)
    role = Column(String(32), nullable=False)
    action = Column(String(100), nullable=False, index=True)
    resource_type = Column(String(64), nullable=False)
    resource_id = Column(String(128), nullable=False, index=True)
    payload_sha256 = Column(String(64), nullable=True)
    details_json = Column(JSON, nullable=True)
    timestamp = Column(DateTime, default=utc_now, nullable=False, index=True)


@event.listens_for(AuditLog, "before_update")
def _prevent_audit_log_update(_mapper, _connection, _target):
    raise ValueError("AuditLog entries are append-only and cannot be modified.")


@event.listens_for(AuditLog, "before_delete")
def _prevent_audit_log_delete(_mapper, _connection, _target):
    raise ValueError("AuditLog entries are append-only and cannot be deleted.")



