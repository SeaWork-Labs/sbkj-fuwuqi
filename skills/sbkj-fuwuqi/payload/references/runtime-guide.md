# 查询到分析的固定运行方式

Python 3.9+，各技能源目录独立运行，脚本仅标准库。首先python scripts/query_api.py check；Key缺失立即停止，按auth.md提示用户，不打印环境值、不寻找未知凭据。此脚本只检查配置存在，不验证Key有效性。
用户提供Key后按auth.md的7条规则长期安全保存及复用，不在命令、JSON或技能源目录存密钥。BBIAO_SERVER_URL未配时主机默认https://gate.gov-bid.com，运行脚本补/outer-gateway。额度不足给auth.md充值入口。

1. 条件及分析指标明确后生成query.json；先页码1、每页20做样本相关性核对：
~~~bash
python scripts/query_api.py call --endpoint SearchProjectForAI --body query.json --output outputs/sample.json --cache-dir outputs/.api-cache
~~~
2. 用户已明确要全部或同意完整取数后，保持相同条件从1开始：
~~~bash
python scripts/query_api.py call --endpoint SearchProjectForAI --body query.json --output outputs/all.json --all --cache-dir outputs/.api-cache
~~~
需要金额、采购分类、角色、标的物或公告细类时改用searchProjectApi及对应原生参数。下一页只递增页码；不能把下一页当全量。每批关键词一份列表结果，完整分页由hasNext=false结束；失败保留failed_page、complete=false。不设置隐含页数上限。
3. 列表已有字段和来源直接复用；只为用户选定分析指标补查相关最终公告。详情参数见各接口参考，来源collectUrl已有则不重复请求。getZTBStructreDetail补编号和金额；getZTBProjectDetail读完整需求；第二期结构化补标的物/资质/投标记录；附件只按需获取并实际阅读，接口下载状态不是已阅读证据。
4. 根据真实列表/正文和domain-analysis.md制作annotations.json。专属字段、纳入排除、角色、版本、项目关联及金额均带原文来源，不把正则命中当业务核验。实体名称按实际全称，缺可靠统一社会信用代码时不擅自归并相似企业。
5. 多列表批次去重、合并证据并检查完整性：
~~~bash
python scripts/prepare_records.py --search outputs/all.json --details outputs/detail1.json outputs/detail2.json --annotations outputs/annotations.json --output outputs/normalized.json
~~~
--details可省略；这里只展示命令形状，不要求每次补两个详情。多个关键词批次放在--search后。输入文件与输出不能同名。证据field_path为点分路径，参见input-schema.md。
6. 统计与报告导出：
~~~bash
python scripts/analyze.py --input outputs/normalized.json --output-dir outputs/analysis
~~~
未完整采集/核验时默认拒绝，用户接受样本才加--sample。输出statistics.json、report.md和月度、地区、采购单位画像、中标企业画像、关系、专属字段分布CSV；可不交付用户未选的支持文件。
7. 在生成的事实报告上，根据report.md模板和场景任务补充中文分析结论，引用统计键与真实项目证据，保持证据链。模板是报告结构，不是虚构数据；空数据报告如实写无记录。样本不得写市场总规模、确定采购周期或确定未来需求。

缓存和错误：query_api.py的--cache-dir按凭据指纹、接口、条件隔离，默认TTL3600秒；--refresh-cache刷新，标实际fetched_at。429按Retry-After，超60秒停止，临时网络/500等最多2次重试；401/403、额度不足、参数错误停止。异常页不可当0条；多批candidate_total不可直接相加。
源文档中4个详情类接口示例为multipart/form-data头配JSON原始体（缺标准边界）。脚本保留原文写法，未经真实服务端验证；400/415停止，不自动轮换格式。只有已经明确证实接口支持JSON时用--detail-json。第二期详情本来用JSON，2026-09-18以前不请求该接口，无数据时改读正文并标注。
