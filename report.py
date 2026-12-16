"""Write a compact, local review summary using only counters and fixed labels."""


def markdown(result):
    before = result["baseline"]
    lines = [
        "# PatchLoop · 修复记录",
        "",
        f"**{result['verdict']}** · {result['backend']} · {result['executor']} · {result['seconds']:.2f} s",
        "",
        f"基线通过 {before['passed']} 项，失败 {len(before['failed'])} 项。共 {len(result['history'])} 轮，记录到 {result['completion_tokens']} 个生成 token。",
        "",
        "| 轮次 | 状态 | 通过 | 失败 | 新增失败 | 缺失 | 输入字节 | 耗时（秒） |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for trial in result["history"]:
        counts = [
            len(trial[key]) if key in trial else "—"
            for key in ("failed", "regressions", "missing_tests")
        ]
        cells = [
            trial["round"],
            trial["status"],
            trial.get("passed", "—"),
            *counts,
            trial.get("input_bytes", "—"),
            trial["seconds"],
        ]
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    if result.get("planning"):
        lines.extend(
            [
                "",
                "## 每轮搜索策略",
                "",
                "| 轮次 | 上轮信号 | 策略 | 决策来源 | 规划生成 token |",
                "| ---: | --- | --- | --- | ---: |",
            ]
        )
        for trial in result["history"]:
            plan = trial["plan"]
            action = plan["action"]
            if plan.get("recovery"):
                action += f" → expand（公开断言排除 {plan['ruled_out']} 项）"
            lines.append(
                f"| {trial['round']} | {plan['signal']} | {action} | {plan['policy']} | {plan['tokens']} |"
            )
    if result.get("expanded"):
        lines.extend(["", "本轮启用了扩展候选集。每次尝试仅修改一个位置。"])
    if result.get("orchestration") == "team":
        lines.extend(
            [
                "",
                "## 多 Agent 评审",
                "",
                "每轮编号从 0 开始，负数表示未选择。候选仅在通过测试后导出。",
                "",
                "| 轮次 | 故障定位 | 需求分析 | 评审选择 | 评审状态 |",
                "| ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for trial in result["history"]:
            if "panel" not in trial:
                continue
            votes = trial["panel"]
            lines.append(
                f"| {trial['round']} | {votes['localizer']['pick']} | {votes['contract']['pick']} | {votes['review']['pick']} | {votes['review']['status']} |"
            )
    if any(h.get("probe") for h in result["history"]):
        lines.extend(
            [
                "",
                "## 公开断言与候选分歧",
                "",
                "输入由有限整数网格生成。输出是各候选的预测值，需要独立用例判断哪一个符合需求。",
                "",
            ]
        )
        for trial in result["history"]:
            for row in trial.get("probe", []):
                lines.append(
                    f"- 第 {trial['round']} 轮，`{row['function']}` 的 {row['checks']} 条公开断言与 {len(row['compatible'])}/{row['examined']} 个候选一致。"
                )
                if row["witness"]:
                    w = row["witness"]
                    args = ", ".join(f"{k}={v}" for k, v in w["inputs"].items())
                    outputs = "，".join(
                        f"候选 {d['pick']} 得到 {d['value']}" for d in w["outputs"]
                    )
                    lines.append(f"  输入 `{args}` 时，{outputs}。")
        if result["verdict"] == "needs_clarification":
            lines.extend(
                [
                    "",
                    "当前测试无法区分这些候选。请核对期望值并提供额外验收用例，再运行修复。",
                ]
            )
    if "validation_baseline" in result:
        base = result["validation_baseline"]
        lines.extend(
            [
                "",
                "## 独立验收",
                "",
                f"修改前通过 {base['passed']} 项，失败 {base['failed']} 项。仅对通过公开测试的候选执行额外验收。",
                "",
            ]
        )
        for trial in result["history"]:
            check = trial.get("validation")
            if check:
                outcome = "接受" if check["accepted"] else "拒绝"
                lines.append(
                    f"- 第 {trial['round']} 轮通过 {check['passed']}/{check['required']} 项，{outcome}候选。"
                )
    lines.extend(
        [
            "",
            "已导出候选补丁，合并前请人工审查。"
            if result["diff"]
            else "本次未导出补丁。",
            "",
            "表中空缺表示该轮没有对应测量值。此摘要省略源码和测试日志。",
        ]
    )
    return "\n".join(lines) + "\n"
