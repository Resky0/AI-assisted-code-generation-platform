# 日志核查

与 #17 一起升级后，生成请求使用 POST 正文。升级前旧 GET 的提示词仍可能进入外层日志。内层 Nginx 对 API 已关闭访问日志。外层 OpenResty、负载均衡、APM 及 WAF 也须关闭这些路径的请求体和查询串采集。外层可参考 [独立网关配置](nginx/gateway-api.conf)，或在现有 API 代理位置加入以下指令，保留已有的上游、受信转发头和认证配置。不要在日志格式中使用 $request、$request_uri、$args 或 $request_body。

```nginx
access_log off;
proxy_buffering off;
proxy_cache off;
proxy_read_timeout 1200s;
proxy_send_timeout 1200s;
```

避免启用 Spring 请求体、SQL 参数、SDK HTTP 请求及响应的调试日志。用专用合成标记分别验证完成、失败和主动停止，按测试时间窗口在各层搜索原始和 URL 编码形式，只记录命中数。旧 GET 请求的参数仍可能出现在历史日志和归档中。按现有留存制度核对文件所属用户、读取权限、轮转周期、压缩归档、日志平台和备份访问范围。未确认保留要求前不得删除或公开原日志。
