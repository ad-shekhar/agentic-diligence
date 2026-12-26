"""
Step 6 Verification Suite:
- Claim-as-Code YAML/JSON DSL parsing, validation, and epistemic verification
  (`VERIFIED`, `PARTIAL`, `CONTRADICTED`, `INCONCLUSIVE`, missing-telemetry & dark-zone invariants)
- `POST /api/v1/projects/{project_id}/claims/evaluate` RBAC, org-scoping, & AuditLog
- Ed25519 manifest signing, offline verification, & tamper detection (byte flip, delete, wrong key, rewritten checksums)
- `POST /api/v1/reports/bundle` + `cli.py verify <bundle.zip> [--pubkey ...]` CLI exit codes
"""

from datetime import datetime, timedelta, timezone
import json
import uuid
import zipfile

from click.testing import CliRunner
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import AuditLog, Company, Span, Tenant, Trace
from app.db.session import Base, ensure_default_organization, get_db
from app.epistemic.claim_dsl import ClaimSpecValidationError, parse_claim_spec
from app.main import app
from app.reporting.bundle import create_diligence_bundle, verify_diligence_bundle
from app.reporting.signing import (
    generate_ed25519_keypair,
    sign_manifest_ed25519,
    verify_manifest_ed25519,
)
from app.security.auth import Role, ensure_organization, generate_api_key
from cli import cli


@pytest.fixture()
def step6_ctx(tmp_path, monkeypatch):
    """Isolated SQLite DB, AUTH_REQUIRED=true, TestClient, and temp directory."""
    db_file = tmp_path / "step6_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(settings, "AUTH_REQUIRED", True)

    db = TestingSessionLocal()
    ensure_default_organization(db)
    db.commit()

    try:
        with TestClient(app) as client:
            yield client, db, tmp_path
    finally:
        db.close()
        app.dependency_overrides.clear()
        engine.dispose()


def _provision_org(db, org_id: str):
    ensure_organization(db, org_id, name=f"Org {org_id}")
    tenant = Tenant(name=f"Tenant {org_id}")
    db.add(tenant)
    db.flush()
    comp = Company(org_id=org_id, tenant_id=tenant.id, name=f"Target {org_id}")
    db.add(comp)
    db.commit()
    db.refresh(comp)

    admin_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.ADMIN.value, name=f"{org_id}-admin")
    auditor_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.AUDITOR.value, name=f"{org_id}-auditor")
    viewer_key, _ = generate_api_key(db, tenant.id, org_id=org_id, role=Role.VIEWER.value, name=f"{org_id}-viewer")
    return {
        "org_id": org_id,
        "company_id": comp.id,
        "admin": admin_key,
        "auditor": auditor_key,
        "viewer": viewer_key,
    }


def _seed_project_traces(db, org_id: str, company_id: str, total_traces: int = 20, human_traces: int = 2):
    """Seeds deterministic runtime traces (default 18 autonomous / 2 human = 90% autonomy)."""
    now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)
    for i in range(total_traces):
        tid = f"trace-step6-{company_id[:8]}-{i:03d}"
        is_human = i < human_traces
        t = Trace(
            id=tid,
            org_id=org_id,
            company_id=company_id,
            name=f"workflow_{i}",
            start_time=now + timedelta(seconds=i * 10),
            end_time=now + timedelta(seconds=i * 10 + 2),
            duration_ms=2000.0,
            status_code="OK",
            has_human_intervention=is_human,
            total_cost=0.005,
            provenance_hash=f"{i + 1:064x}",
        )
        db.add(t)
        db.flush()

        llm_span = Span(
            id=f"sp-llm-{tid}",
            trace_id=tid,
            name="openai.chat",
            span_kind="llm",
            start_time=t.start_time,
            end_time=t.start_time + timedelta(seconds=1),
            duration_ms=1000.0,
            gen_ai_system="openai",
            gen_ai_model="gpt-4o",
            gen_ai_prompt_tokens=150,
            gen_ai_completion_tokens=50,
            cost=0.005,
        )
        db.add(llm_span)

        if is_human:
            hum_span = Span(
                id=f"sp-hum-{tid}",
                trace_id=tid,
                name="human.approval",
                span_kind="human",
                start_time=t.start_time + timedelta(seconds=1),
                end_time=t.end_time,
                duration_ms=1000.0,
                is_human_intervention=True,
                human_action_type="approval",
            )
            db.add(hum_span)
    db.commit()


def test_claim_dsl_yaml_json_validation_and_epistemic_verdicts(step6_ctx):
    """
    Tests Claim-as-Code YAML & JSON specs, invalid spec 422 errors,
    missing telemetry safety (INCONCLUSIVE), and VERIFIED/PARTIAL/CONTRADICTED verdicts.
    """
    client, db, _ = step6_ctx
    org_a = _provision_org(db, f"org-dsl-a-{uuid.uuid4().hex[:6]}")
    org_b = _provision_org(db, f"org-dsl-b-{uuid.uuid4().hex[:6]}")

    auditor_hdr = {"X-API-Key": org_a["auditor"]}
    viewer_hdr = {"X-API-Key": org_a["viewer"]}
    org_b_hdr = {"X-API-Key": org_b["auditor"]}

    # Unit check invalid spec parser diagnostics
    with pytest.raises(ClaimSpecValidationError):
        parse_claim_spec("")
    with pytest.raises(ClaimSpecValidationError):
        parse_claim_spec("claims:\n  autonomy:\n    lower_bound: 95\n    upper_bound: 50", spec_format="yaml")
    with pytest.raises(ClaimSpecValidationError):
        parse_claim_spec({"claims": {"security": {"max_tool_risk_tier": "SUPER_ADMIN"}}}, spec_format="json")

    # 1. Create empty project (ZERO telemetry) -> all rules MUST be INCONCLUSIVE, never VERIFIED
    proj_empty = client.post(
        "/api/v1/projects",
        json={"name": "Empty Telemetry Project", "target_system": "NoTraceBot"},
        headers={"X-API-Key": org_a["admin"]},
    ).json()

    yaml_spec = """
version: "1.0"
target: "MeasuredAgent"
min_sample_size: 15
claims:
  autonomy:
    lower_bound: 85.0
    tolerance_pct: 5.0
  economics:
    cpt_upper_bound: 0.02
  resilience:
    hhi_provider_index: 5000
    cascade_multiplier_max: 2.0
  security:
    max_tool_risk_tier: MEDIUM
    max_unconstrained_write_tools: 0
"""
    res_empty = client.post(
        f"/api/v1/projects/{proj_empty['id']}/claims/evaluate",
        content=yaml_spec.encode("utf-8"),
        headers={**auditor_hdr, "Content-Type": "application/yaml"},
    )
    assert res_empty.status_code == 200, res_empty.text
    empty_data = res_empty.json()
    assert empty_data["spec_format"] == "yaml"
    assert empty_data["summary"]["verified"] == 0
    assert empty_data["summary"]["inconclusive"] == empty_data["summary"]["total_claims"]
    assert empty_data["summary"]["overall_verdict"] == "CONDITIONAL"
    assert all(r["verdict"] == "INCONCLUSIVE" for r in empty_data["results"])

    # Invalid YAML returns HTTP 422 cleanly
    bad_res = client.post(
        f"/api/v1/projects/{proj_empty['id']}/claims/evaluate",
        content=b"claims:\n  unknown_section: {foo: 1}",
        headers={**auditor_hdr, "Content-Type": "application/yaml"},
    )
    assert bad_res.status_code == 422

    # Viewer and cross-org callers receive 403 Forbidden
    assert (
        client.post(
            f"/api/v1/projects/{proj_empty['id']}/claims/evaluate",
            content=yaml_spec.encode("utf-8"),
            headers={**viewer_hdr, "Content-Type": "application/yaml"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{proj_empty['id']}/claims/evaluate",
            content=yaml_spec.encode("utf-8"),
            headers={**org_b_hdr, "Content-Type": "application/yaml"},
        ).status_code
        == 403
    )

    # 2. Seed deterministic traces (20 traces: 18 autonomous / 2 human = 90.0% autonomy, $0.005 CPT, 100% openai HHI=10000, LOW tool risk)
    proj_real = client.post(
        "/api/v1/projects",
        json={"name": "Measured Project", "target_system": "MeasuredBot"},
        headers={"X-API-Key": org_a["admin"]},
    ).json()
    _seed_project_traces(db, org_a["org_id"], proj_real["company_id"], total_traces=20, human_traces=2)

    json_spec = {
        "version": "1.0",
        "min_sample_size": 15,
        "claims": {
            "autonomy": {"lower_bound": 92.0, "tolerance_pct": 5.0},  # 90.0% is within 5pp -> PARTIAL
            "economics": {"cpt_upper_bound": 0.02},                   # $0.005 <= $0.02 -> VERIFIED
            "resilience": {"hhi_provider_index": 5000, "cascade_multiplier_max": 2.0},  # 10000 > 5000 -> CONTRADICTED; 1.0 <= 2.0 -> VERIFIED
            "security": {"max_tool_risk_tier": "MEDIUM", "max_unconstrained_write_tools": 0},  # LOW <= MEDIUM -> VERIFIED; 0 <= 0 -> VERIFIED
        },
    }
    res_real = client.post(
        f"/api/v1/projects/{proj_real['id']}/claims/evaluate",
        json=json_spec,
        headers=auditor_hdr,
    )
    assert res_real.status_code == 200, res_real.text
    eval_data = res_real.json()
    assert eval_data["spec_format"] == "json"

    by_id = {entry["claim_id"]: entry for entry in eval_data["results"]}
    assert by_id["DSL-AUTONOMY-LOWER"]["verdict"] == "PARTIAL"
    assert by_id["DSL-ECON-CPT"]["verdict"] == "VERIFIED"
    assert by_id["DSL-RESIL-HHI"]["verdict"] == "CONTRADICTED"
    assert by_id["DSL-RESIL-CASCADE"]["verdict"] == "VERIFIED"
    assert by_id["DSL-SEC-TOOL-TIER"]["verdict"] == "VERIFIED"
    assert by_id["DSL-SEC-UNCONSTRAINED"]["verdict"] == "VERIFIED"
    assert eval_data["summary"]["overall_verdict"] == "FAIL"
    assert len(by_id["DSL-ECON-CPT"]["evidence_references"][0]["trace_ids"]) > 0

    # Verify AuditLog recorded CLAIM_DSL_EVALUATE for proj_real
    audit_row = (
        db.query(AuditLog)
        .filter(
            AuditLog.org_id == org_a["org_id"],
            AuditLog.action == "CLAIM_DSL_EVALUATE",
            AuditLog.resource_id == proj_real["id"],
        )
        .first()
    )
    assert audit_row is not None
    assert audit_row.payload_sha256 == eval_data["spec_sha256"]

    # 3. Missing-telemetry / dark-zone latency heuristic check:
    # Seed 16 traces where 7 traces have human-inferred latency > 300s (unknown/inferred > 35%),
    # proving the Claim DSL widens bounds / returns INCONCLUSIVE rather than coercing to VERIFIED.
    proj_dark = client.post(
        "/api/v1/projects",
        json={"name": "Dark Zone Project", "target_system": "DarkBot"},
        headers={"X-API-Key": org_a["admin"]},
    ).json()
    _seed_project_traces(db, org_a["org_id"], proj_dark["company_id"], total_traces=16, human_traces=0)
    # Mark 7 traces with an unpriced UNKNOWN-cost span + high latency gap so dark-zone / unknown evidence triggers
    dark_traces = db.query(Trace).filter(Trace.company_id == proj_dark["company_id"]).limit(7).all()
    for dt in dark_traces:
        from app.db.models import CostStatus
        sp = dt.spans[0]
        sp.gen_ai_system = "custom_unpriced"
        sp.gen_ai_model = "mystery-7b"
        sp.cost = 0.0
        sp.cost_status = CostStatus.UNKNOWN
    db.commit()

    dark_res = client.post(
        f"/api/v1/projects/{proj_dark['id']}/claims/evaluate",
        json={"claims": {"economics": {"cpt_upper_bound": 0.05}}},
        headers=auditor_hdr,
    )
    assert dark_res.status_code == 200
    assert dark_res.json()["results"][0]["verdict"] != "VERIFIED"


def test_ed25519_signing_tamper_detection_and_cli_verify(step6_ctx):
    """
    Tests Ed25519 manifest signing, API signed bundle generation (`POST /api/v1/reports/bundle`),
    tamper detection (byte mutation, deleted file, rewritten checksums, wrong public key),
    and `cli.py verify <bundle.zip>` CLI exit codes.
    """
    client, db, tmp_path = step6_ctx
    org = _provision_org(db, f"org-sign-{uuid.uuid4().hex[:6]}")
    admin_hdr = {"X-API-Key": org["admin"]}

    proj = client.post(
        "/api/v1/projects",
        json={"name": "Signed Bundle Project", "target_system": "SignedBot"},
        headers=admin_hdr,
    ).json()
    _seed_project_traces(db, org["org_id"], proj["company_id"], total_traces=16, human_traces=1)

    out_dir = tmp_path / "bundle_out"
    sign_res = client.post(
        "/api/v1/reports/bundle",
        json={"project_id": proj["id"], "sign": True, "output_dir": str(out_dir)},
        headers=admin_hdr,
    )
    assert sign_res.status_code == 200, sign_res.text
    sdata = sign_res.json()
    bundle_path = sdata["bundle_path"]
    assert sdata["signed"] is True
    assert sdata["signature"]["signature_alg"] == "Ed25519"
    assert len(sdata["signature"]["public_key_fingerprint"]) == 64

    pub_file = tmp_path / "bundle_pubkey.pem"
    pub_file.write_text(sdata["public_key_pem"], encoding="utf-8")

    # AuditLog must record BUNDLE_SIGN
    sign_log = db.query(AuditLog).filter(AuditLog.org_id == org["org_id"], AuditLog.action == "BUNDLE_SIGN").first()
    assert sign_log is not None

    # Offline verification via library & CLI passes (exit code 0)
    verify_ok = verify_diligence_bundle(bundle_path, public_key=str(pub_file))
    assert verify_ok["is_valid"] is True
    assert verify_ok["status"] == "VERIFIED"
    assert verify_ok["signature"]["signature_valid"] is True

    runner = CliRunner()
    cli_ok = runner.invoke(cli, ["verify", bundle_path, "--pubkey", str(pub_file)])
    assert cli_ok.exit_code == 0, cli_ok.output
    assert "[PASSED] VERIFIED" in cli_ok.output
    assert "Ed25519 [VALID]" in cli_ok.output

    # Tamper Case 1: Flip a single byte inside diligence_package.json WITHOUT updating checksums
    tampered_byte_zip = tmp_path / "tampered_byte.zip"
    with zipfile.ZipFile(bundle_path, "r") as zin, zipfile.ZipFile(tampered_byte_zip, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "diligence_package.json":
                raw = b" " + raw[1:]
            zout.writestr(item, raw)

    assert verify_diligence_bundle(str(tampered_byte_zip))["is_valid"] is False
    cli_tampered = runner.invoke(cli, ["verify", str(tampered_byte_zip)])
    assert cli_tampered.exit_code != 0

    # Tamper Case 2: Attacker modifies diligence_package.json AND rewrites checksums.sha256
    # -> Ed25519-signed manifest["bundle_checksums"] catches it!
    rewritten_zip = tmp_path / "rewritten_checksums.zip"
    with zipfile.ZipFile(bundle_path, "r") as zin, zipfile.ZipFile(rewritten_zip, "w") as zout:
        import hashlib
        entries = {item.filename: zin.read(item.filename) for item in zin.infolist()}
        entries["diligence_package.json"] = b'{"tampered": true}'
        entries["checksums.sha256"] = "\n".join(
            f"{hashlib.sha256(data).hexdigest()}  {name}"
            for name, data in sorted(entries.items())
            if name not in ("checksums.sha256", "VERIFICATION_README.txt")
        ).encode("utf-8") + b"\n"
        for name, data in entries.items():
            zout.writestr(name, data)

    res_rewritten = verify_diligence_bundle(str(rewritten_zip))
    assert res_rewritten["is_valid"] is False
    assert any("Signed manifest hash mismatch" in e for e in res_rewritten["errors"])

    # Tamper Case 3: Deleted file inside archive
    deleted_zip = tmp_path / "deleted_file.zip"
    with zipfile.ZipFile(bundle_path, "r") as zin, zipfile.ZipFile(deleted_zip, "w") as zout:
        for item in zin.infolist():
            if item.filename != "diligence_report.pdf":
                zout.writestr(item, zin.read(item.filename))

    assert verify_diligence_bundle(str(deleted_zip))["is_valid"] is False
    assert runner.invoke(cli, ["verify", str(deleted_zip)]).exit_code != 0

    # Tamper Case 4: Wrong Ed25519 public key
    _, wrong_pub_pem = generate_ed25519_keypair()
    wrong_pub_file = tmp_path / "wrong_pub.pem"
    wrong_pub_file.write_bytes(wrong_pub_pem)

    res_wrong_key = verify_diligence_bundle(bundle_path, public_key=str(wrong_pub_file))
    assert res_wrong_key["is_valid"] is False
    assert res_wrong_key["signature"]["signature_valid"] is False
    cli_wrong_key = runner.invoke(cli, ["verify", bundle_path, "--pubkey", str(wrong_pub_file)])
    assert cli_wrong_key.exit_code != 0

    # Direct unit test on canonical signing & verification helpers
    priv_pem, pub_pem = generate_ed25519_keypair()
    sample_manifest = {"manifest_version": "1.0.0", "company": {"id": "c1"}, "artifacts": []}
    signed_m, _ = sign_manifest_ed25519(sample_manifest, private_key=priv_pem)
    assert verify_manifest_ed25519(signed_m, public_key=pub_pem)["signature_valid"] is True
    signed_m["company"]["id"] = "tampered"
    assert verify_manifest_ed25519(signed_m, public_key=pub_pem)["signature_valid"] is False

    # Direct helper check on unsigned vs signed create_diligence_bundle path cleanly covered
    unsigned_zip = tmp_path / "unsigned_check.zip"
    create_diligence_bundle({"company": {"name": "u"}, "audit_manifest": {"chain_of_custody_seal": {"digest": "abc"}}}, str(unsigned_zip), sign=False)
    assert verify_diligence_bundle(str(unsigned_zip))["is_valid"] is True
