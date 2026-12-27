def quality(records, negative):
    rows = [r["alignment"] for r in records if "alignment" in r]
    worst = max(r["median"] for r in rows)
    p90 = max(r["p90"] for r in rows)
    matched = min(r["rate"] for r in rows)
    enough = all(sum(s["matched"]>=3 for s in r["regions"].values())>=6 for r in rows)
    ok = (worst<.75 and p90<1.7 and matched>=.90 and enough
          and max(r["train_median"] for r in rows)<.5)
    n = sum(r["matched"] for r in rows)
    checks = [dict(name="alignment", value=worst, unit="px", sample_count=n,
                status="pass" if ok else "fail",
                reason=f"按帧取最差留出中位数，最差 P90 为 {p90:.3f} px，最低匹配率 {matched:.1%}。",
                suggested_fix="" if ok else "查看各区残差和失配数，重选帧或修正映射。"),
              dict(name="linear_negative", value=negative[0], unit="%", sample_count=negative[1],
                   status="warn", reason="有符号母版的负通道样本占比，仅作诊断。", suggested_fix="复核暗部显示映射。")]
    for name,reason in [("ground_seam","未判定天地边界"),("coverage_uniformity","未划定有效天空"),
                        ("star_halo","未标定亮星剖面"),("ring_residual","未标定径向背景"),
                        ("shadow_clipping_pct","未验收显示映射"),("visual_review","待人工复核")]:
        checks.append(dict(name=name, value=None, unit="", sample_count=0, status="unknown",
                           reason=reason, suggested_fix="开发版未标定，请在本地复核。"))
    return dict(status="warn" if ok else "fail", checks=checks)

def faint_check(records):
    """Never score a partial diagnostic as a pass."""
    samples = [r.get("faint",{}) for r in records if "alignment" in r]
    valid = [s for s in samples if "in_view" in s]
    n = sum(s["in_view"] for s in valid)
    matched = sum(s["matched"] for s in valid)
    if not n:
        return dict(name="faint_recovery",status="unknown",sample_count=0,value=None,unit="%",
                    reason="未取得足够的独立暗候选点，亮星结果不代表暗星。",
                    suggested_fix="请查看暗天裁切。")
    missing = len(samples)-len(valid)
    return dict(name="faint_recovery",status="warn" if missing or matched<.90*n else "pass",
                sample_count=n,value=100*matched/n,unit="%",
                reason=f"低信噪候选匹配 {matched}/{n}，另有 {missing} 帧缺少测量。候选可能含噪点，未用于拟合。",
                suggested_fix="查看暗天裁切和低覆盖区。")
