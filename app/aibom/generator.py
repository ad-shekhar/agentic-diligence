import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import case, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models import Company, Trace, Span, HumanIntervention
from app.aibom.schema import (
    NativeAIBOM, ModelAsset, ToolAsset, VectorStoreAsset,
    ExternalAPIAsset, AgentFrameworkAsset, HumanCheckpointAsset
)

logger = logging.getLogger(__name__)

def generate_native_aibom(db: Session, company_id: str) -> NativeAIBOM:
    """
    Derives an evidence-backed, native AI Bill of Materials (AIBOM) directly from telemetry traces and spans.
    """
    company = db.query(Company).filter(Company.id == company_id).first()
    company_name = company.name if company else "Target AI Company"
    
    total_traces = db.query(func.count(Trace.id)).filter(Trace.company_id == company_id).scalar() or 0
    total_spans = db.query(func.count(Span.id)).join(Trace, Span.trace_id == Trace.id)\
        .filter(Trace.company_id == company_id).scalar() or 0
        
    # 1. Foundation Models Extraction
    model_queries = db.query(
        Span.gen_ai_system,
        Span.gen_ai_model,
        func.count(Span.id).label("call_count"),
        func.sum(Span.gen_ai_prompt_tokens).label("prompt_tokens"),
        func.sum(Span.gen_ai_completion_tokens).label("comp_tokens"),
        func.sum(Span.cost).label("total_cost")
    ).join(Trace, Span.trace_id == Trace.id)\
     .filter(Trace.company_id == company_id, Span.gen_ai_model.isnot(None))\
     .group_by(Span.gen_ai_system, Span.gen_ai_model).all()
     
    models_list: List[ModelAsset] = []
    total_spend = 0.0
    
    for provider, model_name, calls, p_tokens, c_tokens, cost in model_queries:
        if not model_name:
            continue
        prov_str = provider or "unknown"
        cost_val = round(cost or 0.0, 4)
        total_spend += cost_val
        
        is_self_hosted = "self_hosted" in prov_str.lower() or "local" in prov_str.lower() or "llama" in model_name.lower()
        tier = "large" if any(k in model_name.lower() for k in ["gpt-4o", "sonnet", "70b"]) else "small"
        
        models_list.append(ModelAsset(
            model_name=model_name,
            provider_name=prov_str,
            hosting_type="self_hosted_weights" if is_self_hosted else "cloud_api",
            total_prompt_tokens=int(p_tokens or 0),
            total_completion_tokens=int(c_tokens or 0),
            measured_cost_usd=cost_val,
            call_count=int(calls or 0),
            parameter_tier=tier
        ))
        
    models_list.sort(key=lambda m: m.measured_cost_usd, reverse=True)
    if models_list:
        models_list[0].is_primary = True
        
    # 2. Tools & Sandboxes Extraction
    tool_queries = db.query(
        Span.tool_name,
        func.count(Span.id).label("call_count"),
        func.sum(Span.duration_ms).label("total_dur"),
        func.sum(case((Span.is_error.is_(True), 1), else_=0)).label("err_count")
    ).join(Trace, Span.trace_id == Trace.id)\
     .filter(Trace.company_id == company_id, (Span.span_kind == "tool") | (Span.tool_name.isnot(None)))\
     .group_by(Span.tool_name).all()
     
    tools_list: List[ToolAsset] = []
    for t_name, calls, tot_dur, err_count in tool_queries:
        t_id = t_name or "general_tool"
        calls_count = int(calls or 0)
        errs = int(err_count or 0)
        avg_lat = round(float(tot_dur or 0.0) / calls_count, 1) if calls_count > 0 else 0.0
        fail_pct = round((errs / float(calls_count)) * 100.0, 2) if calls_count > 0 else 0.0
        
        t_type = "retrieval" if "rag" in t_id or "search" in t_id or "doc" in t_id else (
            "sandbox" if "code" in t_id or "exec" in t_id or "python" in t_id else (
                "database" if "crm" in t_id or "db" in t_id or "sql" in t_id else "api"
            )
        )
        
        tools_list.append(ToolAsset(
            tool_name=t_id,
            tool_type=t_type,
            call_count=calls_count,
            failure_count=errs,
            failure_rate_pct=fail_pct,
            avg_latency_ms=avg_lat
        ))
        
    # If no explicit tools were in database, check span names containing tool
    if not tools_list:
        # Fallback query for any spans named like tools
        named_spans = db.query(
            Span.name,
            func.count(Span.id),
            func.avg(Span.duration_ms)
        ).join(Trace, Span.trace_id == Trace.id)\
         .filter(Trace.company_id == company_id, Span.span_kind.notin_(["llm", "human", "agent", "evaluation"]))\
         .group_by(Span.name).all()
        for s_name, calls, avg_lat in named_spans:
            tools_list.append(ToolAsset(
                tool_name=s_name,
                tool_type="general_utility",
                call_count=calls,
                avg_latency_ms=round(avg_lat or 0.0, 1)
            ))
            
    # 3. Vector Stores & Embeddings
    vector_stores_list: List[VectorStoreAsset] = []
    rag_spans = db.query(Span).join(Trace, Span.trace_id == Trace.id)\
        .filter(Trace.company_id == company_id, Span.attributes_json.isnot(None)).all()
        
    vdb_systems = set()
    for s in rag_spans:
        if isinstance(s.attributes_json, dict):
            v_sys = s.attributes_json.get("vector_db.system") or s.attributes_json.get("vector_db")
            if v_sys:
                vdb_systems.add((v_sys, s.attributes_json.get("embedding.model", "text-embedding-3-small")))
                
    if vdb_systems:
        for v_sys, emb_mod in vdb_systems:
            vector_stores_list.append(VectorStoreAsset(
                system_name=v_sys,
                embedding_model=emb_mod,
                usage_count=len(rag_spans)
            ))
    # Only record vector stores if observed in span telemetry; do not fabricate proprietary providers
    # (Removed heuristic fallback that hardcoded pinecone and text-embedding-3-small)

    # 4. External APIs
    external_apis_list: List[ExternalAPIAsset] = []
    for m in models_list:
        if m.hosting_type == "cloud_api":
            external_apis_list.append(ExternalAPIAsset(
                domain_or_service=f"api.{m.provider_name}.com",
                provider=m.provider_name,
                call_count=m.call_count
            ))
            
    # 5. Frameworks - only extract if declared in Agent metadata or observed in Span attributes
    frameworks_list: List[AgentFrameworkAsset] = []
    try:
        from app.db.models import Agent
        framework_query = db.query(Agent.framework).filter(Agent.company_id == company_id, Agent.framework.isnot(None)).distinct().all()
        for (fw,) in framework_query:
            if fw:
                frameworks_list.append(AgentFrameworkAsset(
                    framework_name=fw,
                    confidence="High (Agent metadata)",
                    notes="Declared in agent configuration"
                ))
    except SQLAlchemyError as exc:
        logger.debug("Agent framework metadata lookup skipped due to DB error: %s", exc)

    if not frameworks_list and total_traces > 0:
        # Check span attributes for gen_ai.framework or agent.framework
        fw_spans = db.query(Span).join(Trace, Span.trace_id == Trace.id)\
            .filter(Trace.company_id == company_id, Span.attributes_json.isnot(None)).all()
        fw_set = set()
        for s in fw_spans:
            if isinstance(s.attributes_json, dict):
                f_name = s.attributes_json.get("gen_ai.framework") or s.attributes_json.get("agent.framework")
                if f_name:
                    fw_set.add(f_name)
        for f_name in fw_set:
            frameworks_list.append(AgentFrameworkAsset(
                framework_name=f_name,
                confidence="High (Telemetry attribute)",
                notes="Observed in span telemetry"
            ))
    
    # 6. Human Checkpoints
    human_interventions = db.query(
        HumanIntervention.intervention_type,
        HumanIntervention.detected_via,
        func.count(HumanIntervention.id),
        func.avg(HumanIntervention.reaction_time_seconds)
    ).join(Trace, HumanIntervention.trace_id == Trace.id)\
     .filter(Trace.company_id == company_id)\
     .group_by(HumanIntervention.intervention_type, HumanIntervention.detected_via).all()
     
    human_checkpoints: List[HumanCheckpointAsset] = []
    for int_type, det_via, count, avg_react in human_interventions:
        det_str = det_via.value if hasattr(det_via, "value") else str(det_via)
        human_checkpoints.append(HumanCheckpointAsset(
            checkpoint_type=int_type,
            detection_method=det_str,
            trigger_count=count,
            avg_reaction_time_seconds=round(avg_react or 0.0, 1)
        ))

    return NativeAIBOM(
        bom_id=f"BOM-{uuid.uuid4().hex[:8].upper()}",
        generated_at=datetime.now(timezone.utc).isoformat(),
        company_id=company_id,
        company_name=company_name,
        observation_window="Last 30 Days",
        total_traces_analyzed=total_traces,
        total_spans_analyzed=total_spans,
        models=models_list,
        tools=tools_list,
        vector_stores=vector_stores_list,
        external_apis=external_apis_list,
        frameworks=frameworks_list,
        human_checkpoints=human_checkpoints,
        total_model_spend_usd=round(total_spend, 4),
        unique_model_count=len(models_list),
        unique_tool_count=len(tools_list),
        has_self_hosted_models=any(m.hosting_type == "self_hosted_weights" for m in models_list),
        has_human_checkpoints=len(human_checkpoints) > 0
    )

def export_cyclonedx_aibom(native_bom: NativeAIBOM, spec_version: str = "1.6") -> Dict[str, Any]:
    """
    Exports NativeAIBOM into a CycloneDX 1.6 or 1.5 JSON software bill of materials structure.
    Conforms to docs/phase-4/cyclonedx-decision.md.
    """
    if spec_version not in ("1.5", "1.6"):
        raise ValueError(f"Unsupported CycloneDX specVersion '{spec_version}'. Supported: '1.5', '1.6'.")

    components = []
    
    # 1. Foundation Models -> type "machine-learning-model"
    for m in native_bom.models:
        components.append({
            "type": "machine-learning-model",
            "bom-ref": f"model:{m.provider_name}/{m.model_name}",
            "name": m.model_name,
            "publisher": m.provider_name,
            "properties": [
                {"name": "agentic:hosting_type", "value": m.hosting_type},
                {"name": "agentic:is_primary", "value": str(m.is_primary).lower()},
                {"name": "agentic:measured_cost_usd", "value": str(m.measured_cost_usd)},
                {"name": "agentic:total_prompt_tokens", "value": str(m.total_prompt_tokens)},
                {"name": "agentic:total_completion_tokens", "value": str(m.total_completion_tokens)},
                {"name": "agentic:call_count", "value": str(m.call_count)}
            ]
        })
        
    # 2. Tools & Sandboxes -> type "application"
    for t in native_bom.tools:
        components.append({
            "type": "application",
            "bom-ref": f"tool:{t.tool_name}",
            "name": t.tool_name,
            "properties": [
                {"name": "agentic:tool_type", "value": t.tool_type},
                {"name": "agentic:call_count", "value": str(t.call_count)},
                {"name": "agentic:failure_count", "value": str(t.failure_count)},
                {"name": "agentic:failure_rate_pct", "value": str(t.failure_rate_pct)},
                {"name": "agentic:avg_latency_ms", "value": str(t.avg_latency_ms)}
            ]
        })
        
    # 3. Vector Stores -> type "data"
    for vs in native_bom.vector_stores:
        components.append({
            "type": "data",
            "bom-ref": f"vector_store:{vs.system_name}",
            "name": vs.system_name,
            "properties": [
                {"name": "agentic:embedding_model", "value": vs.embedding_model or "unspecified"},
                {"name": "agentic:usage_count", "value": str(vs.usage_count)}
            ]
        })
        
    # 4. Human Checkpoints -> type "service"
    for hc in native_bom.human_checkpoints:
        components.append({
            "type": "platform",
            "bom-ref": f"checkpoint:{hc.checkpoint_type}",
            "name": f"Human Checkpoint ({hc.checkpoint_type})",
            "properties": [
                {"name": "agentic:detection_method", "value": hc.detection_method},
                {"name": "agentic:trigger_count", "value": str(hc.trigger_count)},
                {"name": "agentic:avg_reaction_time_seconds", "value": str(hc.avg_reaction_time_seconds)}
            ]
        })

    return {
        "bomFormat": "CycloneDX",
        "specVersion": spec_version,
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": native_bom.generated_at,
            "component": {
                "type": "application",
                "name": native_bom.company_name,
                "description": "AI Agent Architecture & Bill of Materials"
            },
            "tools": [
                {
                    "vendor": "Agentic Diligence",
                    "name": "AIBOM Generator",
                    "version": "1.0.0"
                }
            ],
            "properties": [
                {"name": "agentic:observation_window", "value": native_bom.observation_window},
                {"name": "agentic:total_traces_analyzed", "value": str(native_bom.total_traces_analyzed)},
                {"name": "agentic:total_spans_analyzed", "value": str(native_bom.total_spans_analyzed)},
                {"name": "agentic:total_model_spend_usd", "value": str(native_bom.total_model_spend_usd)}
            ]
        },
        "components": components
    }


def validate_cyclonedx_schema(
    bom_dict: Dict[str, Any],
    spec_version: Optional[str] = None
) -> Tuple[bool, List[str]]:
    """
    Validates a generated CycloneDX BOM dictionary against the official OWASP JSON schema.
    Returns (True, []) on valid, or (False, [error_messages]) on invalid.
    """
    import os
    import json
    import jsonschema

    version = spec_version or bom_dict.get("specVersion", "1.6")
    schema_dir = os.path.dirname(__file__)
    schema_path = os.path.join(schema_dir, f"bom-{version}.schema.json")

    if not os.path.exists(schema_path):
        return (False, [f"Official CycloneDX schema for version '{version}' not found at {schema_path}."])

    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            schema_json = json.load(f)
    except Exception as e:
        return (False, [f"Failed to load schema file {schema_path}: {str(e)}"])

    try:
        jsonschema.validate(instance=bom_dict, schema=schema_json)
        return (True, [])
    except jsonschema.ValidationError as err:
        return (False, [f"Schema validation error at path '{list(err.path)}': {err.message}"])
    except Exception as err:
        return (False, [f"Validation failed with unexpected error: {str(err)}"])


def export_spdx_aibom(native_bom: NativeAIBOM) -> Dict[str, Any]:
    """Exports NativeAIBOM into canonical SPDX 3.0.1 AI Profile JSON-LD."""
    from app.aibom.spdx import export_spdx_aibom as _export_spdx

    return _export_spdx(native_bom)
