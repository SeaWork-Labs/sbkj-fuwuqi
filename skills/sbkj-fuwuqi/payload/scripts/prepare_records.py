"""Prepare an evidence-backed analytical dataset from query results and reviewed annotations."""
import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def write(path, value):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def identity(row):
    n=row.get("id",row.get("notice_id"))
    stamp=row.get("publishTime",row.get("publish_time"))
    if not isinstance(n,(int,str)) or isinstance(n,bool) or not re.fullmatch(r"[0-9]+",str(n)) or int(n)<=0:
        raise ValueError("公告ID必须是正整数或纯数字字符串")
    if not isinstance(stamp,str):
        raise ValueError("缺公告实际发布时间")
    datetime.fromisoformat(stamp)
    return str(int(n)),stamp

def evidence_ok(v):
    return (isinstance(v,dict) and all(isinstance(v.get(k),str) and v[k].strip()
             for k in ("source_file","field_path","queried_at","quote"))
            and len(v["quote"].strip())>=2)

def verify_evidence(ev, base, expected_key=None):
    """Verify that the cited quote actually appears in the cited local JSON field."""
    if not evidence_ok(ev): return False
    p=Path(ev["source_file"])
    if not p.is_absolute():p=base/p
    try:
        raw=read(p)
        if not isinstance(raw,dict):return False
        timestamps={x for x in (raw.get("queried_at"),raw.get("fetched_at")) if isinstance(x,str)}
        for page in raw.get("pages",[]):
            if isinstance(page,dict) and isinstance(page.get("fetched_at"),str):timestamps.add(page["fetched_at"])
        if ev["queried_at"] not in timestamps:return False
        parts=ev["field_path"].split(".")
        if expected_key:
            linked=None
            if parts[0]=="records" and len(parts)>2 and isinstance(raw.get("records"),list):
                linked=identity(raw["records"][int(parts[1])])
            elif isinstance(raw.get("query"),dict):
                q=raw["query"]
                if q.get("id",q.get("projectId")) is not None:
                    linked=identity({"id":q.get("id",q.get("projectId")),"publishTime":q.get("publishTime")})
            elif raw.get("notice_id") is not None:
                linked=identity(raw)
            if linked!=expected_key:return False
        value=raw
        for part in parts:
            if isinstance(value,list):value=value[int(part)]
            elif isinstance(value,dict):value=value[part]
            else:return False
        text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
        return ev["quote"] in text
    except (OSError,ValueError,KeyError,IndexError,TypeError):
        return False

def names(value):
    if not isinstance(value,list):return []
    result=[]
    for v in value:
        name=v.get("name") if isinstance(v,dict) else v
        if isinstance(name,str) and name.strip() and name.strip() not in result:result.append(name.strip())
    return result

def prepare(search_paths,detail_paths,annotation_path):
    source_rows={}
    sources=[]
    windows=set()
    issues=[]
    complete=True
    for path in search_paths:
        data=read(path)
        if not isinstance(data,dict) or not isinstance(data.get("records"),list):
            raise ValueError("列表文件必须是query_api.py生成的结果对象")
        if data.get("count_only"):
            raise ValueError("仅计数结果不能用于明细分析")
        complete=complete and data.get("complete") is True and not data.get("error")
        q=data.get("query",{})
        start,end=q.get("startDate"),q.get("endDate")
        if not isinstance(start,str) or not isinstance(end,str):raise ValueError("列表文件缺查询日期")
        windows.add((start[:10],end[:10]))
        sources.append({"file":str(Path(path).resolve()),"endpoint":data.get("endpoint"),
                        "query":q,"queried_at":data.get("queried_at"),"complete":data.get("complete"),
                        "candidate_total":data.get("candidate_total"),"error":data.get("error")})
        for row in data["records"]:
            key=identity(row)
            if key not in source_rows:
                source_rows[key]=(row,{"source_file":str(Path(path).resolve()),
                    "endpoint":data.get("endpoint"),"queried_at":data.get("queried_at")})
    if len(windows)!=1:raise ValueError("各关键词批次必须覆盖同一个起止日期，不能混用不同观察窗口")
    details={}
    for path in detail_paths:
        data=read(path)
        if not isinstance(data,dict) or data.get("complete") is not True or data.get("error"):
            issues.append({"file":str(path),"issue":"详情失败或不完整，未用于补字段"});continue
        q=data.get("query",{})
        n=q.get("id",q.get("projectId"));stamp=q.get("publishTime")
        key=identity({"id":n,"publishTime":stamp})
        details.setdefault(key,[]).append((data,Path(path).resolve()))
    annotations=read(annotation_path)
    if not isinstance(annotations,list):raise ValueError("核验文件必须为JSON数组")
    reviewed={}
    base=Path(annotation_path).resolve().parent
    for annotation in annotations:
        key=identity(annotation)
        if key in reviewed:raise ValueError("同公告不能有重复核验结论")
        if key not in source_rows:raise ValueError("核验公告不在本次列表范围内")
        reviewed[key]=annotation
    records=[]
    rejected=[]
    for key,(row,origin) in source_rows.items():
        a=reviewed.get(key)
        if not a or a.get("relevance")!="verified":
            if a and a.get("relevance")=="excluded" and (
                not isinstance(a.get("exclusion_reason"),str) or not a["exclusion_reason"].strip()
                or not verify_evidence(a.get("exclusion_evidence"),base,key)):
                raise ValueError("排除公告也须记录具体原因和原文依据")
            rejected.append({"notice_id":key[0],"publish_time":key[1],"reason":"excluded" if a and a.get("relevance")=="excluded" else "unreviewed"})
            continue
        if not verify_evidence(a.get("relevance_evidence"),base,key):
            raise ValueError("相关性核验缺可验证的原文证据: "+key[0])
        buyers=names(row.get("partAInfo") or row.get("partANameList"))
        supplier_candidates=names(row.get("partBInfo") or row.get("partBNameList"))
        structured=None
        for detail,path in details.get(key,[]):
            if detail.get("endpoint","").endswith("/getZTBStructreDetail"):
                body=detail.get("response",{}).get("data")
                if isinstance(body,dict):
                    buyers=names(body.get("partyAInfo")) or buyers
                    supplier_candidates=names(body.get("partyBInfo")) or supplier_candidates
                    structured=(body,detail,path)
        # Entity confirmation and award status need reviewed evidence; candidate names are not winners.
        category=a.get("notice_type")
        if category not in {"tender","award","candidate","contract","change","other"}:
            raise ValueError("必须核验公告类型")
        if not verify_evidence(a.get("type_evidence"),base,key):raise ValueError("公告类型缺证据")
        validity=a.get("validity","uncertain")
        if validity not in {"effective","superseded","uncertain"}:raise ValueError("有效状态无效")
        if validity=="effective" and not verify_evidence(a.get("validity_evidence"),base,key):
            raise ValueError("有效记录缺证据")
        winners=[]
        for item in a.get("winners",[]):
            if not isinstance(item,dict) or not isinstance(item.get("name"),str) or not item["name"].strip():
                raise ValueError("中标企业名称无效")
            if category!="award" or not verify_evidence(item.get("evidence"),base,key) or item["name"] not in item["evidence"]["quote"]:
                raise ValueError("中标企业必须为成交结果且有原文证据")
            if item["name"] not in winners:winners.append(item["name"])
        if a.get("buyers") is not None:
            if not verify_evidence(a.get("buyers_evidence"),base,key):raise ValueError("采购方修正缺证据")
            if not isinstance(a["buyers"],list) or any(not isinstance(x,str) or not x.strip() for x in a["buyers"]):
                raise ValueError("采购方名称须为字符串数组")
            if any(x not in a["buyers_evidence"]["quote"] for x in a["buyers"]):raise ValueError("采购方名称未见于原文")
            buyers=list(dict.fromkeys(a["buyers"]))
        project_key=a.get("project_key")
        if project_key and (not isinstance(project_key,str) or not verify_evidence(a.get("project_evidence"),base,key)):
            raise ValueError("跨公告项目关联缺真实编号或原文证据")
        section=a.get("section_key") or ""
        if not isinstance(section,str):raise ValueError("标段键须为字符串")
        if section and not verify_evidence(a.get("section_evidence"),base,key):raise ValueError("标段对应缺证据")
        features={}
        for name,item in a.get("features",{}).items():
            if not isinstance(item,dict) or not verify_evidence(item.get("evidence"),base,key):
                raise ValueError("专属字段缺原文证据: "+name)
            if item.get("value") is not None:features[name]=item
        amounts=[]
        for item in a.get("amounts",[]):
            if not isinstance(item,dict) or item.get("kind") not in {"budget","award","quote","framework"}:
                raise ValueError("金额口径须为budget/award/quote/framework")
            try:
                amount=Decimal(str(item["value_yuan"]))
                if not amount.is_finite() or amount<0:raise ValueError()
            except (KeyError,ValueError,InvalidOperation):raise ValueError("金额须为非负有限元值") from None
            if not verify_evidence(item.get("evidence"),base,key):raise ValueError("金额缺原文证据")
            if not isinstance(item.get("conversion_note"),str) or not item["conversion_note"].strip():
                raise ValueError("必须说明原币种、单位及转换依据")
            supplier=item.get("supplier")
            if supplier and (supplier not in winners or item["kind"]!="award"):
                raise ValueError("企业归属金额必须对应已核实中标企业")
            if supplier and not verify_evidence(item.get("allocation_evidence"),base,key):
                raise ValueError("金额与企业对应关系缺证据，不能把项目总额全额分配给每家企业")
            # No summation until the project/package and effective version are verified.
            sum_eligible=bool(project_key and validity=="effective" and item.get("sum_eligible") is True)
            if sum_eligible and not verify_evidence(item.get("scope_evidence"),base,key):
                raise ValueError("可累计金额缺项目/标段金额边界证据")
            fact_key=f"{project_key}:{section}:{item['kind']}:{supplier or '_total'}" if sum_eligible else None
            amounts.append(dict(item,value_yuan=str(amount),sum_eligible=sum_eligible,fact_key=fact_key))
        region=a.get("region")
        if region:
            if not verify_evidence(a.get("region_evidence"),base,key):raise ValueError("地区映射缺证据")
        else:
            region=row.get("areaName") or row.get("proviceCode") or "未披露"
        records.append({"notice_id":key[0],"publish_time":key[1],"title":row.get("title",""),
            "notice_type":category,"validity":validity,"region":region,"buyers":buyers,
            "supplier_candidates":supplier_candidates,"winners":winners,"project_key":project_key,
            "section_key":section,"amounts":amounts,"features":features,
            "source":origin,"annotation":a,"structured_detail_available":structured is not None})
    start,end=next(iter(windows))
    return {"schema":"shibo-analysis-v1","created_at":datetime.now(timezone.utc).isoformat(),
        "scope":{"start_date":start,"end_date":end,"collection_complete":complete,
            "candidate_notices":len(source_rows),"verified_notices":len(records),
            "excluded_notices":sum(x["reason"]=="excluded" for x in rejected),
            "unreviewed_notices":sum(x["reason"]=="unreviewed" for x in rejected),
            "review_complete":all(x["reason"]=="excluded" for x in rejected)},
        "sources":sources,"issues":issues,"records":records,"not_analyzed":rejected}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--search",nargs="+",required=True)
    p.add_argument("--details",nargs="*",default=[])
    p.add_argument("--annotations",required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    try:
        if Path(a.output).resolve() in {Path(x).resolve() for x in a.search+a.details+[a.annotations]}:
            raise ValueError("输出不可覆盖输入")
        value=prepare(a.search,a.details,a.annotations);write(a.output,value)
        print(json.dumps(value["scope"],ensure_ascii=False))
    except (OSError,ValueError,TypeError,KeyError):
        p.exit(2,"PREPARE_ERROR: 请核对数据结构、实际公告标识和可验证的字段证据；未输出原始异常\n")

if __name__=="__main__":main()
