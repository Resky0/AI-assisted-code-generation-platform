# 迁移对账与历史缺失

对数据库运行以下只读查询，用 mysql 的 -N -B 输出生成 UTF-8 TSV。旧库没有任务表时去掉 LEFT JOIN，并用 a.generationStatus 替换 COALESCE(t.phase,a.generationStatus)。

```sql
SELECT a.id, COALESCE(a.codeGenType,''), COALESCE(a.deployKey,''), COALESCE(t.phase,a.generationStatus)
FROM app a LEFT JOIN generation_task t ON t.activeApp=a.id
WHERE a.isDelete=0 ORDER BY a.id;
```

在可访问两个实际挂载根目录的受信环境执行。默认要求两个目录是不同的挂载点，普通备份目录或导出的卷快照需显式使用 --offline。

```sh
python3 deploy/check_apps.py /app/tmp/code_output /app/tmp/code_deploy < apps.tsv > before.json
python3 deploy/check_apps.py --offline /restore/code_output /restore/code_deploy --compare before.json < apps.tsv > restored.json
python3 deploy/check_apps.py /app/tmp/code_output /app/tmp/code_deploy --compare before.json < apps.tsv > after.json
```

返回 0 表示全部可核对，1 表示有构建中、缺失或无类型记录，2 表示挂载、输入异常或比对不一致。入口哈希用于检测变更，源码及资源完整性还需验证备份归档校验和、源码下载和页面实际渲染。输出含业务 ID，请限制访问。

两个 6 月 1 日的历史 HTML 页面在旧版迁移前已缺失源码与发布文件。保留历史记录和原链接状态，仅报告 CHECK_FILES。不能把历史回答视为已发布版本。先核实可信备份、部署时间与内容，隔离验证通过并获授权后再恢复。不得用占位页掩盖缺失。

本地运行 `python3 -B deploy/test_check_apps.py` 验证对账逻辑。
