"""Assemble the original-design scientific review packet from checked-in evidence."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from phase5_science_inventory import (
    PHASE0,
    ROOT,
    digest,
    gold_inventory,
    material_inventory,
    read_json,
)

PHASE1 = ROOT / "artifacts/v171_phase1"
PHASE5 = ROOT / "artifacts/v171_phase5/science"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_rows(path, records):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def mappings():
    result = []
    for row in rows(PHASE1 / "candidate_mapping_dossiers.csv"):
        conditions = json.loads(row["applicability_conditions"])
        evidence = json.loads(row["evidence_refs"])
        assert row["review_status"] == "unreviewed" and row["quantitative_count_allowed"] == "no"
        assert not any(row[key] for key in ("reviewer_id", "reviewed_at", "available_at"))
        result.append({
            "动作": row["exercise_name"], "动作ID": row["exercise_id"], "定义版本": row["definition_version"],
            "提案ID": row["dossier_id"], "解剖目标或名词线索": row["target_id"] or row["source_muscle_tag"],
            "提案角色": row["source_proposed_role"], "当前归档角色": row["participation_role"],
            "档案已知条件": json.dumps({k: v for k, v in conditions.items() if v is not None}, ensure_ascii=False),
            "动作条件核查": row["notes"],
            "待核字段": " / ".join(k for k, v in conditions.items() if v is None),
            "已齐原文线索": json.dumps(evidence, ensure_ascii=False),
            "尚缺的定位及适用范围": ("先核定稳定解剖实体。" if not row["target_id"] else "") +
                "用该动作与实际器械、角度、握法、活动范围等条件匹配的证据核实参与角色。逐段确认版本、可用 span 和组件权利。",
            "审核人与授权": "待外部证据。独立专业审核人、时间和允许用途未提供。",
            "可执行后续": "核实原文及适用条件，再由审核人逐项批准或拒绝。批准后按有效版本绑定，撤销沿用现有事件账本。",
            "生产定量": "关闭",
        })
    assert len(result) == 52 and len({item["动作ID"] for item in result}) == 19
    assert len({item["提案ID"] for item in result}) == 52
    assert Counter(item["当前归档角色"] for item in result)["unknown"] == 22
    return result


def materials():
    decisions = material_inventory()
    inventory = {row["material_id"]: row for row in read_json(PHASE0 / "material_inventory.json")["materials"]}
    permissions = {row["material_id"]: row for row in rows(PHASE0 / "rights_matrix.csv")}
    matches = {row["material_id"]: row for row in rows(PHASE0 / "deduplication_matrix.csv")}
    claims = rows(PHASE0 / "source_claim_candidate_matrix.csv")
    results = []
    for identity in decisions["original_works"] + decisions["additional_works"]:
        version, permission, match = inventory[identity], permissions[identity], matches[identity]
        locators = [row for row in claims if row["source_id"] == identity]
        assert version["source_locator"] and locators and permission["new_production_use_approved"] == "no"
        results.append({
            "材料": identity, "原11份分母": "否，额外追加" if identity == "M12" else "是",
            "DOI": version["doi"], "正式名称": version["actual_title"],
            "已核文件版本": version["version_type"], "卷期页": version["volume_issue_pages"],
            "文件SHA256": version["sha256"], "正文定位": version["source_locator"],
            "候选主张定位": " / ".join(dict.fromkeys(row["source_page_or_span"] for row in locators)),
            "已绑定主张或缺口": " / ".join(dict.fromkeys(row["existing_bound_claim_evidence"] for row in locators)),
            "同工作版本": match["same_work_match"], "来源库版本": match["source_versions"],
            "文档条款": permission["rights_statement"], "组件与全文权利": permission["text_mining_and_component_scope"],
            "商业复用范围": permission["commercial_reuse_status"], "公开许可依据": permission["rights_url"],
            "阅读核查范围": version["content_audit_status"], "解释候选": version["supported_product_use"],
            "数值用途与限制": version["unsupported_product_use"], "新增生产用途": "未批准",
            "补件": version["supplementary_material_status"],
        })
    assert len(results) == 12 and len({row["DOI"].casefold() for row in results}) == 12
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--m12-supplement", type=Path, help="Optional public publisher DOCX for hash comparison")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    candidate_rows, material_rows = mappings(), materials()
    write_rows(args.output / "science-mapping-review.csv", candidate_rows)
    write_rows(args.output / "science-material-review.csv", material_rows)
    prior = read_json(PHASE5 / "evidence-inventory.json")
    template = PHASE5 / "independent-annotation-template.json"
    assert read_json(template)["included_cases"] == 0
    sources = [PHASE1 / "candidate_mapping_dossiers.csv", PHASE0 / "material_inventory.json",
        PHASE0 / "rights_matrix.csv", PHASE0 / "deduplication_matrix.csv", PHASE0 / "source_claim_candidate_matrix.csv",
        PHASE5 / "publisher-check.json", PHASE5 / "evidence-inventory.json", template]
    receipt = {
        "scope": "checked-in public metadata and audit references only",
        "input_sha256": {str(path.relative_to(ROOT)): digest(path) for path in sources},
        "mapping_exercises": 19, "mapping_proposals": 52, "unregistered_target_proposals": 22,
        "independent_mapping_approvals": 0, "new_use_approvals": 0,
        "original_sources": 11, "additional_source": "M12",
        "gold": gold_inventory(), "previous_public_locator_checks": prior["governance"]["checked_public_claim_links"],
        "review_inputs_pending": ["独立专业审核人与合规映射版本", "逐项原文主张与组件用途授权",
            "独立标注与分歧裁决", "经授权且符合预注册协议的个人前瞻观察"],
        "new_independent_scores": None,
    }
    if args.m12_supplement:
        size = args.m12_supplement.stat().st_size
        fingerprint = digest(args.m12_supplement)
        assert (size, fingerprint) == (65267, "498e1d49e488485fdaa28fc86f4da91ffdcc4f5df7e48d22b547dda972e7eecb")
        receipt["m12_public_publisher_recheck"] = {
            "publication_url": "https://link.springer.com/article/10.1007/s40279-024-02006-3",
            "official_supplement_url": "https://static-content.springer.com/esm/art%3A10.1007%2Fs40279-024-02006-3/MediaObjects/40279_2024_2006_MOESM1_ESM.docx",
            "file_bytes": size, "sha256": fingerprint, "matches_prior_phase0_and_phase1": True,
            "supplement_scope_confirmed_by": "prior phase0 component inventory", "osm2_reuse_approval": None,
        }
    (args.output / "science-inventory.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
