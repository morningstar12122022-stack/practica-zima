#!/usr/bin/env python3
"""Discover observed procurement routes and directly-following activity edges (Case 2)."""
from pathlib import Path
import argparse
from collections import Counter
import pandas as pd

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--input",default="students.csv")
    ap.add_argument("--out",default=".")
    a=ap.parse_args()
    out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
    df=pd.read_csv(a.input,encoding="utf-8-sig")
    df=df.sort_values(["ProcessInstanceId","EventIndex"])
    routes=[]; edges=[]
    for pid,g in df.groupby("ProcessInstanceId",sort=False):
        completed=g[g.EventType.eq("task_completed")].ActivityName.tolist()
        terminal=g[g.EventType.eq("process_completed")].ActivityName.tolist()
        # Process boundary labels are represented explicitly, but not counted as task activities.
        route=completed + terminal[-1:]
        routes.append({"ProcessInstanceId":pid,"Route":" > ".join(route)})
        edges += list(zip(route,route[1:]))
    counts=Counter(x["Route"] for x in routes)
    variants=pd.DataFrame([
        {"Variant":f"V{i:02d}","Route":route,"NumberOfCases":n,"Share":n/len(routes)}
        for i,(route,n) in enumerate(counts.most_common(),1)
    ])
    variants.to_csv(out/"variants.csv",index=False,encoding="utf-8-sig")
    edge_df=pd.DataFrame(sorted(set(edges)),columns=["SourceActivity","TargetActivity"])
    edge_df.to_csv(out/"student_transitions.csv",index=False,encoding="utf-8-sig")
    # Activity and terminal coverage
    activity=(df[df.EventType.eq("task_completed")]
              .groupby("ActivityName").ProcessInstanceId.nunique()
              .sort_values(ascending=False).rename("Cases").reset_index())
    activity["Share"]=activity.Cases/df.ProcessInstanceId.nunique()
    activity.to_csv(out/"activity_frequency.csv",index=False,encoding="utf-8-sig")
    terminals=(df[df.EventType.eq("process_completed")]
               .groupby(["ActivityName","Result"]).ProcessInstanceId.nunique()
               .rename("Cases").reset_index())
    terminals.to_csv(out/"terminal_frequency.csv",index=False,encoding="utf-8-sig")
    # Transition counts over case-level routes, retaining multiplicity.
    ec=Counter(edges)
    pd.DataFrame([{"SourceActivity":s,"TargetActivity":t,"Count":n}
                  for (s,t),n in ec.most_common()]).to_csv(out/"transition_frequency.csv",index=False,encoding="utf-8-sig")
    print(f"processes={len(routes)}")
    print(f"distinct_full_variants={len(variants)}")
    print(f"distinct_direct_edges={len(edge_df)}")
    print(variants.to_string(index=False))

if __name__=="__main__":
    main()
