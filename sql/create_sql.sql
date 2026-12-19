# 数据库初始化

-- 创建库
create database if not exists yu_ai_code_mother;

-- 切换库
use yu_ai_code_mother;

-- 用户表
-- 以下是建表语句

-- 用户表
create table if not exists user
(
    id           bigint auto_increment comment 'id' primary key,
    userAccount  varchar(256)                           not null comment '账号',
    userPassword varchar(512)                           not null comment '密码',
    userName     varchar(256)                           null comment '用户昵称',
    userAvatar   varchar(1024)                          null comment '用户头像',
    userProfile  varchar(512)                           null comment '用户简介',
    userRole     varchar(256) default 'user'            not null comment '用户角色：user/admin',
    editTime     datetime     default CURRENT_TIMESTAMP not null comment '编辑时间',
    createTime   datetime     default CURRENT_TIMESTAMP not null comment '创建时间',
    updateTime   datetime     default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP comment '更新时间',
    isDelete     tinyint      default 0                 not null comment '是否删除',
    UNIQUE KEY uk_userAccount (userAccount),
    INDEX idx_userName (userName)
) comment '用户' collate = utf8mb4_unicode_ci;

-- 应用表
create table app
(
    id           bigint auto_increment comment 'id' primary key,
    appName      varchar(256)                       null comment '应用名称',
    cover        varchar(512)                       null comment '应用封面',
    initPrompt   text                               null comment '应用初始化的 prompt',
    codeGenType  varchar(64)                        null comment '代码生成类型（枚举）',
    generationStatus varchar(32) default 'INIT'     not null comment 'INIT/GENERATING/READY/FAILED',
    deployKey    varchar(64)                        null comment '部署标识',
    deployedTime datetime                           null comment '部署时间',
    priority     int      default 0                 not null comment '优先级',
    userId       bigint                             not null comment '创建用户id',
    editTime     datetime default CURRENT_TIMESTAMP not null comment '编辑时间',
    createTime   datetime default CURRENT_TIMESTAMP not null comment '创建时间',
    updateTime   datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP comment '更新时间',
    isDelete     tinyint  default 0                 not null comment '是否删除',
    UNIQUE KEY uk_deployKey (deployKey), -- 确保部署标识唯一
    INDEX idx_appName (appName),         -- 提升基于应用名称的查询性能
    INDEX idx_userId (userId)            -- 提升基于用户 ID 的查询性能
) comment '应用' collate = utf8mb4_unicode_ci;

-- 对话历史表
create table chat_history
(
    id          bigint auto_increment comment 'id' primary key,
    message     mediumtext                         not null comment '消息',
    messageType varchar(32)                        not null comment 'user/ai',
    appId       bigint                             not null comment '应用id',
    userId      bigint                             not null comment '创建用户id',
    createTime  datetime default CURRENT_TIMESTAMP not null comment '创建时间',
    updateTime  datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP comment '更新时间',
    isDelete    tinyint  default 0                 not null comment '是否删除',
    INDEX idx_appId (appId),                       -- 提升基于应用的查询性能
    INDEX idx_createTime (createTime),             -- 提升基于时间的查询性能
    INDEX idx_appId_createTime (appId, createTime) -- 游标查询核心索引
) comment '对话历史' collate = utf8mb4_unicode_ci;

create table if not exists ai_model_usage
(
    id bigint auto_increment primary key,
    traceId varchar(64) not null,
    userId bigint not null,
    appId bigint null,
    callType varchar(32) not null,
    modelName varchar(128) null,
    inputTokens bigint default 0 not null,
    outputTokens bigint default 0 not null,
    totalTokens bigint default 0 not null,
    toolRounds int default 0 not null,
    status varchar(32) not null,
    usageSource varchar(32) default 'UNAVAILABLE' not null,
    errorMessage varchar(1000) null,
    startedTime datetime not null,
    finishedTime datetime null,
    latencyMs bigint null,
    createTime datetime default CURRENT_TIMESTAMP not null,
    updateTime datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    unique key uk_traceId (traceId),
    index idx_userId_createTime (userId, createTime),
    index idx_appId_createTime (appId, createTime),
    index idx_callType_status_createTime (callType, status, createTime)
) comment 'AI 模型工作流用量' collate = utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS generation_task (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    taskId CHAR(36) NOT NULL UNIQUE,
    appId BIGINT NOT NULL,
    userId BIGINT NOT NULL,
    requestKey VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    activeApp BIGINT NULL UNIQUE,
    phase VARCHAR(24) NOT NULL,
    seq BIGINT NOT NULL DEFAULT 0,
    snapshot MEDIUMTEXT NOT NULL,
    reason VARCHAR(240),
    createdAt DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updatedAt DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    UNIQUE KEY request_once(appId, userId, requestKey),
    KEY latest_task(appId, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
