"""Deterministic notice statistics, disclosed amounts, profiles, relationships and timelines."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

def notice_key(r):
    return str(int(r["notice_id"])),r["publish_time"]

def project_unit(r):
    return (r["project_key"]+":"+r.get("section_key","")) if r.get("project_key") else "|".join(notice_key(r))

def count_rows(counter):
    return [{"name":name,"notice_count":n} for name,n in sorted(counter.items(),key=lambda x:(-x[1],x[0]))]

def pct(n,d):
    return round(n*100/d,4) if d else None

def analyze(data, sample=False):
    if data.get("schema")!="shibo-analysis-v1":raise ValueError("只接受prepare_records.py的规范化数据")
    scope=data["scope"]
    if not sample and (scope.get("collection_complete") is not True or scope.get("review_complete") is not True):
        raise ValueError("完整统计必须完成采集和相关性核验；样本分析须显式--sample")
    rows=data["records"]
    if len(rows)!=scope["verified_notices"]:raise ValueError("核验计数不一致")
    if len({notice_key(r) for r in rows})!=len(rows):raise ValueError("输入有重复公告，须先规范化去重")
    start=date.fromisoformat(scope["start_date"]);end=date.fromisoformat(scope["end_date"])
    if start>end:raise ValueError("日期窗口倒置")
    for r in rows:
        if not start<=date.fromisoformat(r["publish_time"][:10])<=end:raise ValueError("记录超出观察日期范围")
    amount_groups=defaultdict(list)
    for r in rows:
        for a in r.get("amounts",[]):
            if a.get("sum_eligible") is True and a.get("fact_key"):
                amount_groups[a["fact_key"]].append((r,a))
    accepted=[]
    conflicts=[]
    for key,group in amount_groups.items():
        values={Decimal(a["value_yuan"]) for _,a in group}
        if len(values)!=1:
            conflicts.append({"fact_key":key,"notice_ids":[r["notice_id"] for r,_ in group],
                              "reason":"同一项目标段口径金额不一致，未累计"})
        else:accepted.append(group[0])
    package_scopes=defaultdict(set)
    for r,a in accepted:
        if not a.get("supplier"):package_scopes[(r.get("project_key"),a["kind"])].add(r.get("section_key",""))
    overlaps={k for k,v in package_scopes.items() if "" in v and len(v)>1}
    if overlaps:
        for key in sorted(overlaps):
            conflicts.append({"project_key":key[0],"kind":key[1],"reason":"项目总额与分标段金额重叠，未累计"})
        accepted=[(r,a) for r,a in accepted if (r.get("project_key"),a["kind"]) not in overlaps]
    totals={}
    for kind in ("budget","award","quote","framework"):
        # Use explicitly verified project/package totals only, never every supplier's same project total.
        items=[(r,a) for r,a in accepted if a["kind"]==kind and not a.get("supplier")]
        disclosed=sum(any(a["kind"]==kind for a in r.get("amounts",[])) for r in rows)
        totals[kind]={"disclosed_total_yuan":str(sum((Decimal(a["value_yuan"]) for _,a in items),Decimal(0))) if items else None,
                      "eligible_fact_count":len(items),"notice_ids":[r["notice_id"] for r,_ in items],
                      "disclosed_notice_count":disclosed,"disclosure_pct":pct(disclosed,len(rows)),
                      "no_disclosed_amount_notices":len(rows)-disclosed}
    months={}
    cursor=date(start.year,start.month,1)
    while cursor<=end:
        nxt=(cursor.replace(day=28)+timedelta(days=4)).replace(day=1)
        full=start<=cursor and end>=nxt-timedelta(days=1)
        months[cursor.strftime("%Y-%m")]={"month":cursor.strftime("%Y-%m"),"notice_count":0,"award_notice_count":0,
                                        "full_calendar_month":full}
        cursor=nxt
    types=Counter();regions=Counter()
    buyers=defaultdict(list);suppliers=defaultdict(list)
    projects=defaultdict(list);features=defaultdict(Counter);feature_coverage=Counter()
    for r in rows:
        m=months[r["publish_time"][:7]]
        m["notice_count"]+=1;m["award_notice_count"]+=int(r["notice_type"]=="award")
        types[r["notice_type"]]+=1;regions[str(r.get("region") or "未披露")]+=1
        for b in set(r.get("buyers",[])):buyers[b].append(r)
        if r["notice_type"]=="award" and r.get("validity")=="effective":
            for s in set(r.get("winners",[])):suppliers[s].append(r)
        if r.get("project_key"):projects[r["project_key"]].append(r)
        for name,item in r.get("features",{}).items():
            value=item.get("value")
            values=value if isinstance(value,list) else [value]
            clean_values={str(x) for x in values if x is not None and str(x).strip()}
            if clean_values:feature_coverage[name]+=1
            for x in clean_values:features[name][x]+=1
    previous=None
    for key,m in months.items():
        m["mom_notice_change_pct"]=None
        if not sample and previous and previous["full_calendar_month"] and m["full_calendar_month"] and previous["notice_count"]>0:
            m["mom_notice_change_pct"]=round((m["notice_count"]-previous["notice_count"])*100/previous["notice_count"],4)
        yoy=months.get(f"{int(key[:4])-1:04d}{key[4:]}")
        m["yoy_notice_change_pct"]=(round((m["notice_count"]-yoy["notice_count"])*100/yoy["notice_count"],4)
             if not sample and yoy and yoy["full_calendar_month"] and m["full_calendar_month"] and yoy["notice_count"]>0 else None)
        previous=m
    buyer_profiles=[]
    for name,entries in buyers.items():
        dates=sorted({r["publish_time"][:10] for r in entries})
        gaps=[(date.fromisoformat(b)-date.fromisoformat(a)).days for a,b in zip(dates,dates[1:])]
        shared=Counter()
        for r in entries:
            if len(r.get("buyers",[]))==1 and len(r.get("winners",[]))==1 and r["notice_type"]=="award" and r.get("validity")=="effective":
                shared[r["winners"][0]]+=1
        buyer_profiles.append({"name":name,"notice_count":len(entries),"first_notice_date":dates[0],
            "last_notice_date":dates[-1],"active_months":len({r["publish_time"][:7] for r in entries}),
            "median_distinct_notice_day_gap":median(gaps) if gaps else None,
            "notice_types":dict(Counter(r["notice_type"] for r in entries)),
            "regions":sorted({r.get("region") or "未披露" for r in entries}),
            "cooperating_suppliers":count_rows(shared),"notice_ids":[r["notice_id"] for r in entries]})
    supplier_profiles=[]
    for name,entries in suppliers.items():
        allocated=[a for r,a in accepted if a.get("supplier")==name and a["kind"]=="award"]
        supplier_profiles.append({"name":name,"effective_award_notice_count":len(entries),
            "known_project_units":len({project_unit(r) for r in entries if r.get("project_key")}),
            "regions":sorted({r.get("region") or "未披露" for r in entries}),
            "buyers":sorted({b for r in entries for b in r.get("buyers",[])}),
            "attributed_disclosed_award_yuan":str(sum((Decimal(a["value_yuan"]) for a in allocated),Decimal(0))) if allocated else None,
            "amount_fact_count":len(allocated),"notice_ids":[r["notice_id"] for r in entries]})
    buyer_profiles.sort(key=lambda x:(-x["notice_count"],x["name"]))
    supplier_profiles.sort(key=lambda x:(-x["effective_award_notice_count"],x["name"]))
    # Only unambiguous single-buyer/single-winner awards generate automatic graph edges.
    edges=defaultdict(list)
    award_units=defaultdict(list)
    for r in rows:
        if r["notice_type"]=="award" and r.get("validity")=="effective":
            award_units[project_unit(r)].append(r)
    single_supplier_counter=Counter()
    ambiguous_award_units=0
    for unit,entries in award_units.items():
        signatures={(tuple(sorted(r.get("buyers",[]))),tuple(sorted(r.get("winners",[])))) for r in entries}
        if len(signatures)!=1:
            ambiguous_award_units+=1;continue
        bs,ss=next(iter(signatures))
        if len(ss)==1:single_supplier_counter[ss[0]]+=1
        if len(bs)==len(ss)==1:
            edges[(bs[0],ss[0])].append({"unit":unit,"notice_ids":[r["notice_id"] for r in entries]})
    relations=[{"buyer":b,"supplier":s,"award_unit_count":len(units),"units":units} for (b,s),units in sorted(edges.items())]
    denominator=sum(single_supplier_counter.values())
    top3=sum(sorted(single_supplier_counter.values(),reverse=True)[:3])
    timelines=[{"project_key":k,"notices":[{"notice_id":r["notice_id"],"publish_time":r["publish_time"],
                 "notice_type":r["notice_type"],"validity":r.get("validity"),"title":r["title"]}
                for r in sorted(v,key=lambda x:x["publish_time"])]} for k,v in sorted(projects.items())]
    dimensions=[{"dimension":name,"value":value,"notice_count":n,"field_disclosed_notices":feature_coverage[name],
                 "field_coverage_pct":pct(feature_coverage[name],len(rows))}
                for name,counts in sorted(features.items()) for value,n in sorted(counts.items(),key=lambda x:(-x[1],x[0]))]
    return {"schema":"shibo-statistics-v1","mode":"sample" if sample else "complete_scope",
        "scope":scope,"sources":data.get("sources",[]),
        "summary":{"verified_notice_count":len(rows),"distinct_known_projects":len(projects),
            "notices_without_project_key":sum(not r.get("project_key") for r in rows),
            "buyer_count":len(buyers),"effective_award_supplier_count":len(suppliers),
            "amount_conflict_count":len(conflicts),"ambiguous_award_units":ambiguous_award_units},
        "amounts":totals,"amount_conflicts":conflicts,"monthly":list(months.values()),
        "notice_types":count_rows(types),"regions":count_rows(regions),
        "buyer_profiles":buyer_profiles,"supplier_profiles":supplier_profiles,"relationships":relations,
        "concentration":{"single_supplier_award_unit_count":denominator,"top3_count":top3,
            "top3_single_supplier_award_unit_pct":pct(top3,denominator),
            "definition":"仅有效单一中标企业公告关联的项目标段，缺项目编号时按公告为单元；多中标、主体冲突排除，非全市场份额"},
        "features":dimensions,"project_timelines":timelines,
        "limits":["统计范围为所选日期、地区和关键词检索形成的公开公告，不代表未公开采购。",
                  "金额仅累计已核实项目/标段及有效版本的披露总额，预算、成交、报价、框架分别列示。",
                  "企业统计为公开中标活动记录，不能推导中标率、订单收入、市场份额或未来采购承诺。",
                  "公告发布间隔不等于采购周期；多期数据充分且口径一致时才能讨论季节性。"]}

def cell(value):
    if isinstance(value,(dict,list)):value=json.dumps(value,ensure_ascii=False)
    if value is None:return ""
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):return "'"+value
    return value

def export_csv(path, rows, fields):
    with Path(path).open("w",encoding="utf-8-sig",newline="") as fp:
        w=csv.writer(fp);w.writerow(fields)
        for row in rows:w.writerow([cell(row.get(f)) for f in fields])

def render(report):
    s=report["summary"];scope=report["scope"]
    lines=["# 招投标分析报告","",f"分析范围：{scope['start_date']}至{scope['end_date']}；模式：{report['mode']}。",
           f"候选公告{scope['candidate_notices']}条，核验纳入{s['verified_notice_count']}条；"
           f"已关联项目{s['distinct_known_projects']}个，{s['notices_without_project_key']}条公告缺可靠项目关联。",
           "","> 本文件为已计算的事实报告；业务判断须结合专属字段、数据覆盖及引用证据补充。",
           "","## 披露金额","", "| 口径 | 可累计披露金额（元） | 金额事实数 |","| --- | ---: | ---: |"]
    for k,label in [("budget","预算"),("award","成交"),("quote","报价"),("framework","框架估算")]:
        a=report["amounts"][k];lines.append(f"| {label} | {a['disclosed_total_yuan'] if a['disclosed_total_yuan'] is not None else '无可累计数据'} | {a['eligible_fact_count']} |")
    lines+=["","## 月度统计","","| 月份 | 公告数 | 成交公告数 | 完整自然月 | 环比变化% |","| --- | ---: | ---: | --- | ---: |"]
    for m in report["monthly"]:
        rate=m["mom_notice_change_pct"]
        lines.append(f"| {m['month']} | {m['notice_count']} | {m['award_notice_count']} | {'是' if m['full_calendar_month'] else '否'} | {rate if rate is not None else '不适用'} |")
    lines+=["","## 采购单位画像","","| 单位 | 相关公告数 | 活跃月份 | 首次公告 | 最近公告 |","| --- | ---: | ---: | --- | --- |"]
    for b in report["buyer_profiles"]:
        lines.append(f"| {b['name'].replace('|','／')} | {b['notice_count']} | {b['active_months']} | {b['first_notice_date']} | {b['last_notice_date']} |")
    lines+=["","## 中标企业画像","","| 企业 | 有效成交公告数 | 地区 |","| --- | ---: | --- |"]
    for b in report["supplier_profiles"]:
        lines.append(f"| {b['name'].replace('|','／')} | {b['effective_award_notice_count']} | {'、'.join(b['regions']).replace('|','／')} |")
    lines+=["","## 口径及限制",""]+["- "+x for x in report["limits"]]
    if report["amount_conflicts"]:lines+=["",f"金额冲突{len(report['amount_conflicts'])}项已排除，详见statistics.json。"]
    return "\n".join(lines)+"\n"

def save_bundle(report, directory):
    p=Path(directory);p.mkdir(parents=True,exist_ok=True)
    (p/"statistics.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    (p/"report.md").write_text(render(report),encoding="utf8")
    exports={"monthly":["month","notice_count","award_notice_count","full_calendar_month","mom_notice_change_pct","yoy_notice_change_pct"],
             "buyer_profiles":["name","notice_count","active_months","first_notice_date","last_notice_date","median_distinct_notice_day_gap","cooperating_suppliers","notice_ids"],
             "supplier_profiles":["name","effective_award_notice_count","known_project_units","regions","buyers","attributed_disclosed_award_yuan","amount_fact_count","notice_ids"],
             "relationships":["buyer","supplier","award_unit_count","units"],
             "features":["dimension","value","notice_count","field_disclosed_notices","field_coverage_pct"],
             "regions":["name","notice_count"]}
    for name,fields in exports.items():export_csv(p/(name+".csv"),report[name],fields)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True);p.add_argument("--output-dir",required=True)
    p.add_argument("--sample",action="store_true",help="显式允许不完整样本，只输出样本结论")
    a=p.parse_args()
    try:
        target=Path(a.output_dir)/"statistics.json"
        if Path(a.input).resolve()==target.resolve():raise ValueError("输出不可覆盖输入")
        data=json.loads(Path(a.input).read_text(encoding="utf-8-sig"))
        report=analyze(data,a.sample);save_bundle(report,a.output_dir)
        print(json.dumps(report["summary"],ensure_ascii=False))
    except (OSError,ValueError,TypeError,KeyError,ArithmeticError):
        p.exit(2,"ANALYSIS_ERROR: 请核对完整性、核验状态、日期及金额口径；样本须显式--sample\n")

if __name__=="__main__":main()
