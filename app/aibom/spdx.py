"""
SPDX 3.0.1 AI Profile JSON-LD Exporter (Step 7).

Derives SPDX 3.0.1 JSON-LD (`@context` + `@graph`) directly from the canonical
`NativeAIBOM` evidence graph so CycloneDX 1.6 ML-BOM and SPDX 3.0 AI Profile
always report identical component inventories and provenance digests.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List

from app.aibom.schema import NativeAIBOM

SPDX_301_CONTEXT = "https://spdx.org/rdf/3.0.1/spdx-context.jsonld"


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", (value or "unknown").strip())
    return cleaned.strip("-") or "unknown"


def export_spdx_aibom(native_bom: NativeAIBOM) -> Dict[str, Any]:
    """
    Exports `NativeAIBOM` into an SPDX 3.0.1 AI Profile JSON-LD document.
    Includes `@context`, `@graph` with `CreationInfo`, `SoftwareAgent`, `SpdxDocument`,
    root `software_Package`, `ai_AIPackage` models, `software_Package` tools/checkpoints,
    optional `ai_Dataset` vector stores, and explicit `Relationship` edges.
    """
    native_dict = (
        native_bom.model_dump()
        if hasattr(native_bom, "model_dump")
        else native_bom.dict()
    )
    canonical_native_sha = hashlib.sha256(
        json.dumps(native_dict, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    creation_info_id = f"spdx:creation:{_slug(native_bom.bom_id)}"
    agent_id = "spdx:agent:agentic-diligence"
    doc_id = f"spdx:document:{_slug(native_bom.bom_id)}"
    root_pkg_id = f"spdx:system:{_slug(native_bom.company_id)}"

    creation_info = {
        "type": "CreationInfo",
        "spdxId": creation_info_id,
        "specVersion": "3.0.1",
        "created": native_bom.generated_at,
        "createdBy": [agent_id],
        "comment": "Generated deterministically from runtime telemetry by Agentic Diligence.",
    }

    software_agent = {
        "type": "SoftwareAgent",
        "spdxId": agent_id,
        "creationInfo": creation_info_id,
        "name": "Agentic Diligence AIBOM Engine",
        "description": "Evidence-first AI diligence analyzer deriving AI-BOM graphs from telemetry.",
    }

    root_package = {
        "type": "software_Package",
        "spdxId": root_pkg_id,
        "creationInfo": creation_info_id,
        "name": native_bom.company_name,
        "packageVersion": native_bom.bom_id,
        "primaryPurpose": "application",
        "description": (
            f"Target AI agent system '{native_bom.company_name}' "
            f"({native_bom.total_traces_analyzed} traces, {native_bom.total_spans_analyzed} spans)."
        ),
        "verifiedUsing": [
            {
                "type": "Hash",
                "algorithm": "sha256",
                "hashValue": canonical_native_sha,
            }
        ],
    }

    graph: List[Dict[str, Any]] = [creation_info, software_agent, root_package]
    depends_on_targets: List[str] = []

    # 1. Foundation Models -> ai_AIPackage
    for m in native_bom.models:
        model_id = f"spdx:ai-package:{_slug(m.provider_name)}:{_slug(m.model_name)}"
        depends_on_targets.append(model_id)
        graph.append(
            {
                "type": "ai_AIPackage",
                "spdxId": model_id,
                "creationInfo": creation_info_id,
                "name": m.model_name,
                "suppliedBy": m.provider_name,
                "primaryPurpose": "model",
                "ai_modelType": ["largeLanguageModel"],
                "ai_autonomyType": "no" if native_bom.has_human_checkpoints else "yes",
                "ai_domain": ["agentic-workflow"],
                "description": (
                    f"provider={m.provider_name}; hosting={m.hosting_type}; "
                    f"calls={m.call_count}; prompt_tokens={m.total_prompt_tokens}; "
                    f"completion_tokens={m.total_completion_tokens}; cost_usd={m.measured_cost_usd}"
                ),
            }
        )

    # 2. Tools & Sandboxes -> software_Package (category: tool)
    for t in native_bom.tools:
        tool_id = f"spdx:tool:{_slug(t.tool_name)}"
        depends_on_targets.append(tool_id)
        graph.append(
            {
                "type": "software_Package",
                "spdxId": tool_id,
                "creationInfo": creation_info_id,
                "name": t.tool_name,
                "primaryPurpose": "application",
                "description": (
                    f"component_role=tool; tool_type={t.tool_type}; calls={t.call_count}; "
                    f"failures={t.failure_count}; failure_rate_pct={t.failure_rate_pct}; "
                    f"avg_latency_ms={t.avg_latency_ms}"
                ),
            }
        )

    # 3. Vector Stores -> ai_Dataset (strictly only when observed in telemetry)
    for vs in native_bom.vector_stores:
        ds_id = f"spdx:ai-dataset:{_slug(vs.system_name)}"
        depends_on_targets.append(ds_id)
        graph.append(
            {
                "type": "ai_Dataset",
                "spdxId": ds_id,
                "creationInfo": creation_info_id,
                "name": vs.system_name,
                "primaryPurpose": "data",
                "dataset_datasetType": ["structured"],
                "description": (
                    f"embedding_model={vs.embedding_model or 'unspecified'}; "
                    f"usage_count={vs.usage_count}"
                ),
            }
        )

    # 4. Human Checkpoints -> software_Package (category: human_checkpoint)
    for hc in native_bom.human_checkpoints:
        hc_id = f"spdx:checkpoint:{_slug(hc.checkpoint_type)}"
        depends_on_targets.append(hc_id)
        graph.append(
            {
                "type": "software_Package",
                "spdxId": hc_id,
                "creationInfo": creation_info_id,
                "name": f"Human Checkpoint ({hc.checkpoint_type})",
                "primaryPurpose": "other",
                "description": (
                    f"component_role=human_checkpoint; detection_method={hc.detection_method}; "
                    f"trigger_count={hc.trigger_count}; "
                    f"avg_reaction_time_seconds={hc.avg_reaction_time_seconds}"
                ),
            }
        )

    # 5. Relationship Edges
    if depends_on_targets:
        graph.append(
            {
                "type": "Relationship",
                "spdxId": f"spdx:rel:depends-on:{_slug(native_bom.bom_id)}",
                "creationInfo": creation_info_id,
                "relationshipType": "dependsOn",
                "from": root_pkg_id,
                "to": depends_on_targets,
            }
        )

    doc_elements = [el["spdxId"] for el in graph if el.get("spdxId") != creation_info_id]
    spdx_document = {
        "type": "SpdxDocument",
        "spdxId": doc_id,
        "creationInfo": creation_info_id,
        "name": f"SPDX 3.0.1 AI-BOM — {native_bom.company_name}",
        "profileConformance": ["core", "software", "ai"],
        "rootElement": [root_pkg_id],
        "element": doc_elements,
        "verifiedUsing": [
            {
                "type": "Hash",
                "algorithm": "sha256",
                "hashValue": canonical_native_sha,
            }
        ],
    }
    graph.append(spdx_document)

    return {
        "@context": SPDX_301_CONTEXT,
        "@graph": graph,
    }


def count_spdx_ai_components(spdx_doc: Dict[str, Any]) -> Dict[str, int]:
    """Counts exported component nodes by AI-BOM category for parity verification with CycloneDX."""
    graph = spdx_doc.get("@graph", []) if isinstance(spdx_doc, dict) else []
    models = sum(1 for n in graph if n.get("type") == "ai_AIPackage")
    datasets = sum(1 for n in graph if n.get("type") == "ai_Dataset")
    tools = sum(
        1
        for n in graph
        if n.get("type") == "software_Package"
        and str(n.get("spdxId", "")).startswith("spdx:tool:")
    )
    checkpoints = sum(
        1
        for n in graph
        if n.get("type") == "software_Package"
        and str(n.get("spdxId", "")).startswith("spdx:checkpoint:")
    )
    return {
        "models": models,
        "tools": tools,
        "datasets": datasets,
        "checkpoints": checkpoints,
        "total_components": models + tools + datasets + checkpoints,
    }
