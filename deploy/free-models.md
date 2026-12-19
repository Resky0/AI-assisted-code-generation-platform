# 严格免费模型池

上线需同时具备 #17 的后台任务和 #16 的预算及取消机制。缺少生成任务上下文时客户端拒绝发起请求。

1. 使用百炼北京兼容地址 `https://dashscope.aliyuncs.com/compatible-mode/v1`。在对应账号的控制台逐一核对模型版本、有效期、流式与多轮工具能力、上下文长度、思考能力，确认已开启**免费额度用完即停**。以[百炼免费额度说明](https://help.aliyun.com/zh/model-studio/new-free-quota/)及[错误码](https://help.aliyun.com/zh/model-studio/error-code)为准。程序不查询实时余额，也无法替管理员验证控制台开关。
2. 将 `deploy/models/free-models.example.json` 复制为同目录下已忽略的 `free-models.json`。示例默认禁用且过期。填写稳定且非敏感的账号别名、`cn-beijing`、候选版本、已核对能力、过期时间（UTC）、可用场景及真实限制。仅对已核实的版本设置 `enabled` 和 `freeOnlyConfirmed` 为 true。将场景限定在 NAME、ROUTING、HTML、MULTI_FILE、VUE 中。priority 越小越优先。Vue 多轮候选须支持工具及所选的 vueThinking。禁止将密钥放入该文件。
3. Compose 已挂载整个只读配置目录。非 Compose 部署配置 `ai.free-pool-file` 为 JSON 的绝对路径，四个模型客户端必须使用同一账号和北京地址。配置文件可通过原子替换更新。未确认、过期、配置缺失、Redis 异常或地址不匹配时停止调用。SDK 默认名称不会成为付费回退通道。

只有结构化的 `AllocationQuota.FreeTierOnly` 才熔断指定账号、地域和模型版本，且只有未向用户输出、未执行工具的当前阶段允许试用其他兼容版本。每个阶段首轮最多尝试三个不同候选，切换启动窗口为 45 秒。任务总时限另行生效。普通 403、429 和平台额度耗尽不会触发切换。更新免费资格后，管理员需再次核实控制台开关和期限，手工清除对应的单个 Redis 键 `ai:free:exhausted:<account>:cn-beijing:<code>`。该键没有每日重置机制，不得清空整个数据库。
