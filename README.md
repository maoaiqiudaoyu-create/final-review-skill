# 期末快速复习skill

把 **题库、课件或课堂照片**发给 Codex，得到两份可编辑的 Word。平时用**复习大纲**弄懂每一步，考前用 **A4 三栏一页纸**快速回忆公式、答案和易错条件。

**[下载安装包](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip)** · [怎么安装](#怎么安装) · [第一次使用](#第一次使用) · [拿示例题试试](docs/preview/circuits.txt) · [版本记录](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases)

## 同一套题，整理后长什么样？

用 [15 道自编电路题](docs/preview/circuits.txt) 试了一次。两份 Word 都保留了 **6 道填空、6 道选择、3 道计算**。下图截取自两份 Word 的 LibreOffice 预览，点击可放大。

**考前一页纸 · 1 页**　按题型分三栏，题目和答案用不同颜色。看右栏第 1 题，已知条件、公式和代入过程都在两行里。

[![三栏稿上部，左栏是填空，中栏是选择，右栏是含代入步骤的计算题](docs/preview/sheet.png)](docs/preview/sheet.png)

**复习大纲 · 2 页**　同一道题展开后，先算串联总电阻，再用欧姆定律求电流。复习时能看清 2 A 是怎么算出来的。

<img src="docs/preview/outline.png" width="660" alt="大纲第 2 页节选。2 Ω 和 4 Ω 串联，总电阻为 6 Ω。接上 12 V 电源，电流为 12 ÷ 6 = 2 A。">

页数取决于题量、插图和字体。一页放不下时，技能会保留完整题集并说明实际页数。此示例未在 WPS 中复核，也未实际打印。

## 怎么安装

**需要能读写本地项目的 Codex。** 用它打开存放这门课资料的文件夹，复制下面这段话发送即可。技能只安装到当前项目。

```text
请帮我安装「期末快速复习skill」到当前项目。
从下面的 GitHub 链接下载并解压安装包，检查内容后，
把 course-review-builder 文件夹放入当前项目的 .agents/skills/。
如果已有同名技能，请停止安装并告诉我。
请检查 Python 依赖和 LibreOffice 是否可用，列出缺项，不改全局环境。

https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip
```

<details>
<summary>想自己安装，或 Codex 无法下载？展开查看手动步骤</summary>

1. [下载 ZIP](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip) 并解压。保留解压目录中的 `requirements.txt`，需要补装依赖时会用到。
2. 在课程文件夹下依次创建 `.agents` 和 `skills`，已有目录可以直接用。
3. 把包含 `SKILL.md` 的整个 `course-review-builder` 文件夹复制进去。若有同名目录，先备份，避免覆盖已有设置。

```text
我的课程/
├── .agents/
│   └── skills/
│       └── course-review-builder/
│           ├── SKILL.md
│           ├── agents/
│           ├── references/
│           └── scripts/
└── 复习题.docx
```

在 Mac 的访达中，按 `⌘ + Shift + .` 可以显示隐藏文件夹。更多信息见 [Codex 技能目录说明](https://learn.chatgpt.com/docs/build-skills)。

</details>

**检查是否装好**　回到同一个课程项目，新开一次 Codex 会话。输入 `$`，在列表里找到「期末快速复习skill」或 `course-review-builder`。如果找不到，检查文件路径是否正好是 `.agents/skills/course-review-builder/SKILL.md`，尤其注意解压时有没有多套一层目录。

## 第一次使用

把题库拖进对话，支持 Word（.docx）、PDF、PowerPoint（.pptx）、图片和纯文本。有老师的答案、黑板照片或指定样张，也可以一并附上。手头没有题库？打开[这份示例](docs/preview/circuits.txt)，复制题目，粘贴到下面这段话后面。

```text
$course-review-builder 帮我整理这份题库，做一份带解析的复习大纲和一页纸。
计算题写清公式、代入和单位。看不清的数字或有争议的答案请单独标出来。
```

完成后，在课程的 `output/` 文件夹里找通过检查的 Word。试排稿和预览留在 `work/`。如果还没在你使用的办公软件中检查过排版，Codex 会注明哪些内容还需要核对。

### 只想做一件事？

| 你的目标 | 可以直接发给 Codex 的话 |
| --- | --- |
| 只做打印稿 | 帮我生成最终打印版，只要 A4 三栏一页纸。 |
| 查新题 | 对比这两份题库，列出新增题和只换了数字的变式，先别改文件。 |
| 学会一道题 | 讲解第 3 道计算题。第一行写什么？如果时间改成 5 分钟，哪一步要变？ |
| 保留手改内容 | 只改大纲第 5 题的答案，另存一份，其他内容和一页纸都别动。 |
| 核对答案 | 核对老师的答案和我的推导，列出结论不同的题和各自的适用条件。 |

## 常见问题

**没有标准答案也能用吗？** 可以。Codex 会根据题干推导并标成参考答案。脚本会对照已整理的原题清单检查漏题、选项和关键数字，专业结论仍建议对照教材或老师的讲解。手写数字、正负号和复杂图示尽量提供清晰原图。

**打印前要看什么？** 紧凑稿默认从 5.5 磅正文开始试排。先在要打印的软件里确认实际页数、字号、页边距和公式。如果字太小，可以直接说「把字号调大，保留全部题目，需要时可以分成两页」。

<details>
<summary>提示缺少 Python 依赖、无法预览，或想了解系统支持？</summary>

| 功能 | 需要的环境 |
| --- | --- |
| 生成 Word | 推荐 Python 3.12，依赖列在 [requirements.txt](requirements.txt)。Codex 已有可用环境时可跳过安装。 |
| 检查分页 | 需要能从命令行运行 LibreOffice 的 `soffice`。它提供兼容预览，WPS 或 Word 中的分页可能不同。 |
| 照片文字识别 | 可选的本机识别依赖 macOS、Swift 和 Apple Vision。 |
| WPS 页面检查 | 自动化适配 macOS 版 WPS，需授权、Swift 编译器和桌面下的独立工作目录。只操作副本，不发送打印任务。 |

Windows 和 Linux 的完整流程尚未验证。若需要配置独立的 Python 环境，在包含 `requirements.txt` 和 `course-review-builder/` 的解压目录打开终端。以下为 macOS 示例。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -B course-review-builder/scripts/crb.py route "帮我整理一下" --context --attachment
```

返回 `"pair"` 表示脚本能识别制作两份文档的请求。请告诉 Codex 使用该解压目录下的 `.venv/bin/python` 运行脚本，并保留这个环境。

</details>

<details>
<summary>开发者文档和测试命令</summary>

[技能入口](course-review-builder/SKILL.md) · [制作流程](course-review-builder/references/production.md) · [排版参数](course-review-builder/references/defaults.json) · [偏好设置](course-review-builder/references/preferences.json) · [验收规则](course-review-builder/references/quality-gates.md)

在源码仓库根目录运行。测试使用三道临时自编题，覆盖请求识别、选项不一致、原件变更、双稿生成与回读、禁止覆盖。第二条命令还会调用 LibreOffice。

```sh
python -B -m unittest discover -s tests -v
CRB_RENDER=1 python -B -m unittest discover -s tests -v
```

</details>

---

[MIT 许可](LICENSE) · [反馈问题](https://github.com/maoaiqiudaoyu-create/final-review-skill/issues) 时请使用自编示例，避免公开真实试卷、姓名、学号和批注。
