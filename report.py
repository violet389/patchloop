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
            votes = trial["panel"]
            lines.append(
                f"| {trial['round']} | {votes['localizer']['pick']} | {votes['contract']['pick']} | {votes['review']['pick']} | {votes['review']['status']} |"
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
