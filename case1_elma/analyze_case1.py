#!/usr/bin/env python3
"""Conservative, explainable screening of procurement event logs (Case 1)."""
from pathlib import Path
import argparse
import pandas as pd

EXPECTED_ROLE = {
    "Проверка заявки": "specialist",
    "Согласование руководителем": "manager",
    "Согласование бюджета": "finance",
    "Проверка договора": "legal",
    "Исполнение заявки": "procurement",
    "Доработка заявки": "requester",
    "Внеплановая проверка": "auditor",
}
SUCCESS_ORDER = {
    "standard": ["Проверка заявки", "Согласование руководителем",
                 "Согласование бюджета", "Исполнение заявки"],
    "urgent": ["Проверка заявки", "Согласование руководителем",
               "Согласование бюджета", "Исполнение заявки"],
    "contract": ["Проверка заявки", "Согласование руководителем",
                 "Согласование бюджета", "Проверка договора", "Исполнение заявки"],
}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="students.csv")
    ap.add_argument("--out", default=".")
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(args.input, encoding="utf-8-sig")
    df["Timestamp_dt"] = pd.to_datetime(df["Timestamp"], utc=True)
    findings = []
    def add(pid, kind, explanation):
        findings.append({"ProcessInstanceId": pid, "AnomalyType": kind, "Explanation": explanation})

    # Role/activity mismatch: high-confidence structural signal, not a verdict about misconduct.
    done = df[df.EventType.eq("task_completed")]
    for _, r in done.iterrows():
        expected = EXPECTED_ROLE.get(r.ActivityName)
        if expected and pd.notna(r.Role) and r.Role != expected:
            add(r.ProcessInstanceId, "Несоответствие роли",
                f"Этап «{r.ActivityName}» закрыт ролью {r.Role}; ожидаемая по описанию процесса роль — {expected}. EventId={r.EventId}.")

    # Reconstruct each case by numeric EventIndex. Ignore the auditor side-branch for mandatory route checks.
    for pid, g in df.sort_values(["ProcessInstanceId","EventIndex"]).groupby("ProcessInstanceId"):
        tasks = g[g.EventType.eq("task_completed")].copy()
        tasks = tasks[~tasks.ActivityName.eq("Внеплановая проверка")]
        names = tasks.ActivityName.tolist()
        req_type = g.RequestType.dropna().iloc[0]
        terminal = g[g.EventType.eq("process_completed")]
        if terminal.empty:
            continue  # open at the snapshot is not itself anomalous
        terminal_result = terminal.Result.iloc[-1]
        if terminal_result == "fulfilled":
            required = SUCCESS_ORDER.get(req_type, [])
            # Check that mandatory successful stages occur in order, allowing rework cycles.
            pos = -1
            missing = []
            for name in required:
                hits = [i for i, x in enumerate(names) if x == name and i > pos]
                if not hits:
                    missing.append(name)
                else:
                    pos = hits[0]
            if missing:
                add(pid, "Неполный успешный маршрут",
                    "Процесс завершён как fulfilled, но в истории не найден обязательный этап(ы): " +
                    ", ".join(missing) + ". Последовательность: " + " > ".join(names) + ".")
        # A manager return should be followed by requester rework before the next review.
        for i, (_, r) in enumerate(tasks.iterrows()):
            if r.ActivityName == "Согласование руководителем" and r.Result == "return":
                tail = tasks.iloc[i+1:]
                if tail.empty or tail.iloc[0].ActivityName != "Доработка заявки":
                    add(pid, "Возврат без доработки",
                        "Руководитель вернул заявку, но следующим человеческим действием не является «Доработка заявки». Фрагмент: " +
                        " > ".join(names[max(0,i-1):i+3]) + ".")
        # More than two rework cycles are not declared violations; only surfaced for manual review.
        returns = int(((tasks.ActivityName == "Согласование руководителем") & (tasks.Result == "return")).sum())
        if returns >= 3:
            add(pid, "Многократный возврат — ручная проверка",
                f"Зафиксировано {returns} возвратов руководителя. Это может быть допустимо, но требует проверки контекста.")

    # Long task lead time: robust within-activity IQR fence; a queue/wait signal, not labor time.
    created = df[df.EventType.eq("task_created")][["ProcessInstanceId","TaskId","ActivityName","Timestamp","EventId"]].rename(
        columns={"Timestamp":"CreatedAt"})
    closed = df[df.EventType.eq("task_completed")][["ProcessInstanceId","TaskId","Timestamp","EventId"]].rename(
        columns={"Timestamp":"ClosedAt","EventId":"CloseEventId"})
    pairs = created.merge(closed, on=["ProcessInstanceId","TaskId"], how="inner")
    pairs["Hours"] = (pd.to_datetime(pairs.ClosedAt, utc=True)-pd.to_datetime(pairs.CreatedAt, utc=True)).dt.total_seconds()/3600
    for activity, grp in pairs.groupby("ActivityName"):
        if len(grp) < 20: 
            continue
        q1, q3 = grp.Hours.quantile([.25,.75])
        fence = q3 + 3*(q3-q1)
        for _, r in grp[grp.Hours > fence].iterrows():
            add(r.ProcessInstanceId, "Аномально долгая длительность задания",
                f"Задание «{activity}» длилось {r.Hours:.1f} ч; верхняя граница Q3+3×IQR для этой активности — {fence:.1f} ч. Это календарное ожидание, не чистое время работы. TaskId={r.TaskId}.")

    result = pd.DataFrame(findings, columns=["ProcessInstanceId","AnomalyType","Explanation"])
    if not result.empty:
        result = result.drop_duplicates()
    result.to_csv(out/"anomalies.csv", index=False, encoding="utf-8-sig")
    pairs.to_csv(out/"task_durations.csv", index=False, encoding="utf-8-sig")
    # compact quality and coverage summary
    summary = [
        f"rows={len(df)}",
        f"processes={df.ProcessInstanceId.nunique()}",
        f"task_created={int(df.EventType.eq('task_created').sum())}",
        f"task_completed={int(df.EventType.eq('task_completed').sum())}",
        f"open_tasks={int(df.EventType.eq('task_created').sum()-df.EventType.eq('task_completed').sum())}",
        f"completed_processes={int(df.EventType.eq('process_completed').sum())}",
        f"candidate_rows={len(result)}",
        f"candidate_processes={result.ProcessInstanceId.nunique() if not result.empty else 0}",
    ]
    (out/"summary.txt").write_text("\n".join(summary)+"\n", encoding="utf-8")
    print("\n".join(summary))

if __name__ == "__main__":
    main()
