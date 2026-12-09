---
schema_version: 1
doc_type: brief
uuid: "49579b95-0d36-4ae5-a6bb-0aa7ef0ddf99"
skill_id: "bug-rootcause-triage"
title: "bug-rootcause-triage 任务清单"
brief_rev: 1
source: "bootstrap"
author: "bootstrap"
created_at: "2026-11-18T11:09:42+08:00"
updated_at: "2026-11-18T11:09:42+08:00"
is_candidate_shared: false
tags: []
content_hash: ""
---
# bug-rootcause-triage 任务清单

## 目标与产出
- 目标：
- 交付物：
- 验收标准：

## 必要信息要素
| 要素 | 必要性 | 获取方式 | 缺失影响 |
|---|---|---|---|
| 任务目标 | 必须 | 问用户 / 读 SKILL.md description | 阻塞性缺失 |
| skill 描述上下文 | 可选 | 自动（SKILL.md） | 帮助对齐范围 |
| q | 可选 | 问用户 | 影响输出质量 |
| case | 必须 | 问用户 | 影响输出质量 |
| bug_id | 必须 | 问用户 | 影响输出质量 |
| title | 可选 | 默认值： | 影响输出质量 |
| severity | 可选 | 默认值：P2 | 影响输出质量 |
| module | 可选 | 默认值： | 影响输出质量 |
| version | 可选 | 默认值： | 影响输出质量 |
| svn | 可选 | 默认值： | 影响输出质量 |
| root_cause | 可选 | 默认值：代码 | 影响输出质量 |
| config_tags | 可选 | 默认值： | 影响输出质量 |
| code_tags | 可选 | 默认值： | 影响输出质量 |
| symptoms | 可选 | 默认值： | 影响输出质量 |
| aliases | 可选 | 默认值： | 影响输出质量 |
| repro | 可选 | 默认值：有 | 影响输出质量 |
| report | 可选 | 默认值： | 影响输出质量 |
| related | 可选 | 默认值： | 影响输出质量 |
| confidence | 可选 | 默认值：0.5 | 影响输出质量 |
| status | 可选 | 默认值：fixed | 影响输出质量 |
| root_cause_text | 可选 | 默认值： | 影响输出质量 |
| fix_text | 可选 | 默认值： | 影响输出质量 |
| conclusion | 可选 | 默认值： | 影响输出质量 |
| force | 可选 | 问用户 | 影响输出质量 |
| vault | 可选 | 问用户 | 影响输出质量 |
| golden | 可选 | 问用户 | 影响输出质量 |
| verbose | 可选 | 问用户 | 影响输出质量 |
| no_idf | 可选 | 问用户 | 影响输出质量 |
| check | 可选 | 问用户 | 影响输出质量 |
| path | 可选 | 问用户 | 影响输出质量 |
| register | 可选 | 问用户 | 影响输出质量 |
| with_example | 可选 | 问用户 | 影响输出质量 |
| refresh_templates | 可选 | 问用户 | 影响输出质量 |
| source | 可选 | 默认值： | 影响输出质量 |
| step | 可选 | 问用户 | 影响输出质量 |
| tag | 可选 | 问用户 | 影响输出质量 |
| notes_out | 可选 | 问用户 | 影响输出质量 |
| data | 必须 | 问用户 | 影响输出质量 |
| out | 必须 | 问用户 | 影响输出质量 |
| template | 可选 | 问用户 | 影响输出质量 |
| v | 可选 | 问用户 | 影响输出质量 |
| repo | 可选 | 问用户 | 影响输出质量 |
| upstream | 可选 | 问用户 | 影响输出质量 |
| ttl | 可选 | 问用户 | 影响输出质量 |
| offline | 可选 | 问用户 | 影响输出质量 |
| quiet | 可选 | 问用户 | 影响输出质量 |
| json | 可选 | 问用户 | 影响输出质量 |
| auto_update | 可选 | 问用户 | 影响输出质量 |
| no_auto_update | 可选 | 问用户 | 影响输出质量 |
| release | 可选 | 默认值：auto | 影响输出质量 |
| no_vault | 可选 | 问用户 | 影响输出质量 |
| no_skill | 可选 | 问用户 | 影响输出质量 |
| m | 可选 | 问用户 | 影响输出质量 |
| dry_run | 可选 | 问用户 | 影响输出质量 |
| no_write | 可选 | 问用户 | 影响输出质量 |
| synth | 可选 | 默认值：0 | 影响输出质量 |
| strict | 可选 | 问用户 | 影响输出质量 |
| query | 可选 | 默认值： | 影响输出质量 |
| tags | 可选 | 默认值： | 影响输出质量 |
| top | 可选 | 默认值：10 | 影响输出质量 |
| min_score | 可选 | 默认值：0.0 | 影响输出质量 |
| pack | 可选 | 问用户 | 影响输出质量 |
| no_cut | 可选 | 问用户 | 影响输出质量 |
| stats | 可选 | 问用户 | 影响输出质量 |
| references 规范文档 | 可选 | 自动读取 references/*.md | 补充领域约束 |
| 验收标准 | 必须 | 问用户 | 阻塞性缺失 |

## 工作环境
| 项 | 值 / 来源 | 获取方式 |
|---|---|---|
| 本地 Vault | skills/vault-base/references/vault | 自动（R1） |
| 共享环境 | 208 Redis/MySQL | 自动探测（R2/R4） |

## 决策记录（已解决）
| # | 问题 | 结论 | 日期 |
|---|---|---|---|
|  |  |  |  |

## 待澄清 / 待协调
- [ ] （待填）

## 迭代记录
| rev | 日期 | 变更 |
|---|---|---|
| 1 | 2026-11-18 | 初始版本（brief_bootstrap） |
