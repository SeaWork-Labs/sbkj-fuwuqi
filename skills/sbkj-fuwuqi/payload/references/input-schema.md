# 标准化输入与证据

prepare_records.py把列表结果、按需详情和人工/模型审阅结果合并。核验文件annotations.json为JSON数组，每项对应一条真实公告，未出现的公告视为未核验。不要创建虚构公告供演示执行；样例只说明结构。

每项必填：id（真实正整数）、publishTime（原始发布时间）、relevance（verified或excluded）。
纳入记录另填notice_type（tender/award/candidate/contract/change/other）、validity（effective/superseded/uncertain）、relevance_evidence、type_evidence；effective还需validity_evidence。入围公告用other并写明入围特征，不作为award；不能把候选人公示标award。
排除记录必须exclusion_reason、exclusion_evidence。无依据不能排除来人为抬高相关性比例。

每个evidence对象必须source_file、field_path、queried_at、quote，引用已保存的原始JSON或已读附件的本地证据JSON。field_path使用点分路径，数组索引用数字，如records.0.title、response.data.content。quote必须逐字出现在该字段；脚本检查原文、公告id+publishTime对应及查询时间，不能借其他公告的证据。queried_at填原始JSON中的实际queried_at或fetched_at，不填制作报告时间。附件转录证据JSON须有notice_id、publish_time、queried_at并保留原文件及位置。不得把示例电话、日期、企业、ID作为业务数据。

可选字段：

| 字段 | 内容与证据 |
| --- | --- |
| buyers | 采购单位全称数组；修正列表主体时还需buyers_evidence |
| winners | 仅award允许；每项name与evidence，引用成交结果，不能放投标人名单 |
| project_key | 核实的采购主体+项目编号关联键；须project_evidence |
| section_key | 标段键；须section_evidence。项目总额用空字符串，包额用实际包号 |
| region | 统一地区层级的名称/代码；变更原地区须region_evidence |
| features | 对象，字段名使用本Skill专属字段；每项value和evidence，多标签value可数组 |
| amounts | 金额事实数组，按下文记录 |

金额对象：kind为budget/award/quote/framework；value_yuan为非负有限数字字符串；evidence；conversion_note说明原币种、单位及转元依据。原币非人民币不能无汇率依据转元。sum_eligible仅在关联键、有效版本、项目/标段金额边界核实后为true，同时给scope_evidence；其他金额可保留展示但不累计。
供应商归属金额另填supplier（必须在winners中）和allocation_evidence。项目总额不填supplier。一个项目总额与各包金额不可同时累计；事实键由脚本按项目、标段、口径及归属生成。

prepare输出schema=shibo-analysis-v1、scope、sources、issues、records、not_analyzed。scope区分collection_complete、review_complete、candidate_notices、verified_notices、excluded_notices、unreviewed_notices。analyze只接收该规范化结构，不接受一张缺来源的企业排名表。

业务分析时逐字段引用真实JSON。脚本验证原文摘录是否存在，但最终的角色、分类和金额分配仍需要执行者审阅；不能把引文存在等同于业务判断已自动证明。
