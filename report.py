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
