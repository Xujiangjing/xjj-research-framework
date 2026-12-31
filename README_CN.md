# XJJ Research Framework 中文指南

[English](README.md) · [安装与排错](QUICKSTART.md) · [研究流程](docs/LIFECYCLE.md) · [审批配置](docs/USER_GUIDE.md)

这套工具帮你追踪一项研究从选题到写论文的过程。每次重新打开项目，都可以查到一个结论出自哪篇论文、谁复核过、哪些证据还缺，以及上一次为什么决定暂停。

**第一次试用无需 API Key、Claude 账号或审批密钥。** 安装依赖需要联网，示例和测试使用虚构数据。运行 AI 助手时使用你自己的 Claude Code 账号，费用和额度由你的账户承担。

## 1. 在电脑上创建独立副本

建议用 macOS 或 Linux，准备 Git、OpenSSH、Python 3.12。也可以使用 uv 管理 Python。打开终端，在一个没有同名子目录的位置执行以下命令。

```bash
git clone https://github.com/Xujiangjing/xjj-research-framework.git my-research
cd my-research
git remote remove origin
sh setup.sh
```

第三行只断开这个新副本与公共仓库的关联。安装脚本会创建虚拟环境、安装依赖、核对示例并运行测试。当你看到 `Setup complete` 就可以继续。使用 ZIP 时请先按[压缩包说明](QUICKSTART.md#zip-download)初始化 Git。

## 2. 试一个虚构课题

假设一个分类器对 1,000 个样本只错了 5 个。若错误全落在同一个只有 10 个样本的小组里，总错误率是 0.5%，小组错误率却是 50%。这说明为什么只报告平均值可能漏掉一个问题。可以对照[模拟评审](docs/advisory-example.json)和[假设修订记录](docs/memory-example.json)看看研究思路如何变化。

```bash
.venv/bin/python scripts/lab.py init-project --project demo --title "Group errors in a fictional classifier"
.venv/bin/python scripts/lab.py status --project demo
.venv/bin/python scripts/lab.py gate --project demo
```

只需创建一次。最后一条命令预计会返回 `gate is closed` 和退出码 1。此时项目刚进入文献调研阶段，还缺检索记录、文献矩阵和独立审核。可以先查看 [10 个研究阶段](docs/LIFECYCLE.md)。正式研究请换一个项目 ID。

## 3. 用 Claude Code 开展研究（可选）

先检查 [Claude 设置](.claude/settings.json)和 [Hooks](.claude/hooks)，确认信任这个目录后，在项目根目录启动。

```bash
claude --agent research-director
```

使用 `/agents` 和 `/hooks` 查看加载情况。第一次可以给出这样的任务。

> 请检查 demo 当前处于哪个阶段。只读本地资料，用中文说明还缺哪些证据，对比平均错误率和分组错误率。列出一个能推翻假设的例子。不要联网、修改文件、安排实验或推进阶段。

## 4. 开始自己的项目

| 需求 | 操作 |
| --- | --- |
| 查文献 | [检索配置](docs/ACADEMIC_SEARCH.md)。arXiv 搜索无需密钥。Semantic Scholar 使用自己的密钥。 |
| 查看论文原文 | [文档下载说明](docs/DOCUMENT_GATEWAY.md)。摘要不能代替阅读全文。 |
| 想听反方意见 | [选题评审](docs/ADVISORY_REVIEW.md)。评审建议不会自动推进项目。 |
| 接着上次的工作做 | [研究记忆](knowledge/README.md)。先核实旧结论的证据是否仍然有效。 |
| 需要正式审批 | 由负责人本人在自己的终端按[签名说明](docs/USER_GUIDE.md)配置新密钥。只登记公钥，私钥始终自行保管。 |

**请把实际研究记录保存在自己的私有仓库里。** 不要向这个公开仓库提交课题、检索日志、评审内容或账号信息。自动检查能核对文件结构、引用关系和签名，研究结论仍需由人判断。
