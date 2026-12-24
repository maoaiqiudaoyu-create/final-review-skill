# 期末快速复习skill

把 **题库、课件或课堂照片**发给 Codex，得到两份可编辑的 Word。平时用**复习大纲**弄懂每一步，考前用 **A4 三栏一页纸**快速回忆公式、答案和易错条件。

**[下载安装包](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip)** · [怎么安装](#怎么安装) · [第一次使用](#第一次使用) · [用 15 道电路题试用](docs/preview/circuits.txt) · [版本记录](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases)

| 课程预览 | 题量 | 复习大纲 | 考前一页纸 | 重点看什么 |
| --- | ---: | ---: | ---: | --- |
| [自动控制原理](#实际效果自动控制原理96-道题) | 96 题 | 20 页 | [1 页](docs/preview/control-a4.png) | 方框图、公式推导、Bode 图和根轨迹 |
| [PLC 控制](#实际效果plc-控制68-道题) | 68 题 | 15 页 | [1 页](docs/preview/plc-a4.png) | 程序步骤、梯形图、时序图和顺序功能图 |

## 实际效果｜自动控制原理，96 道题

这套题包括 30 道选择、25 道填空、5 道简答、6 道计算和 30 道判断。复习时用 **20 页大纲**逐题看解析，考前用 **1 张 A4** 回顾关键条件、公式和图形。

### 一页纸怎么放下 96 道题？

左栏放填空和选择，中栏放简答和计算第 1–3 题，右栏接着放计算第 4–6 题和判断。方框图、Bode 幅频图和根轨迹图都跟着对应的解题步骤走。

[![自动控制原理三栏稿的全部内容，展示五种题型、彩色题答、两幅方框图、Bode 幅频图和根轨迹图](docs/preview/control-sheet.png)](docs/preview/control-sheet.png)

[放大看三栏内容](docs/preview/control-sheet.png)　·　[看完整 A4 和页底留白](docs/preview/control-a4.png)　·　[直接跳到安装](#怎么安装)

### 同一道计算题，大纲和一页纸各保留什么？

看右栏的**计算第 6 题**。容易看错的地方是图里的 X 点，它在 G₄ **之前**。大纲解释这个位置为什么会影响答案，一页纸把它写在题目旁边，方便看到图就能想起第一步。

| 复习大纲 · 第 16 页节选 | 一页纸 · 右栏放大 |
| :--- | :--- |
| [![大纲逐步辨认反馈点、列节点方程、消去中间量，并说明易错点](docs/preview/control-steps.png)](docs/preview/control-steps.png) | [![紧凑稿保留取样点 X、三路负反馈结构图、三步推导和结论](docs/preview/control-short.png)](docs/preview/control-short.png) |
| 从反馈点开始，列方程、消去中间量，最后解释为什么不能把三个回路的分母直接相乘。 | 保留结构图，把推导压成三步。遮住绿色答案，就能对着图自己重做。 |

<details>
<summary>展开看大纲整页，包括选择题解析、Bode 图和根轨迹图</summary>

点击任意一页放大。第 14 页下半部分写出根轨迹的作图步骤，第 15 页上方给出对应曲线，可以对照检查分离点和虚轴交点。

| 第 1 页 · 题型与答案速查 | 第 14 页 · 幅频图与作图步骤 | 第 15 页 · 根轨迹与稳态误差 |
| :---: | :---: | :---: |
| [![大纲首页，含题量、复习顺序、选择题答案和逐题解析](docs/preview/control-page-1.png)](docs/preview/control-page-1.png) | [![Bode 幅频曲线、分段渐近线与下一题的根轨迹推导](docs/preview/control-page-14.png)](docs/preview/control-page-14.png) | [![根轨迹图，以及稳态误差题中课堂解法和稳定性条件的对照](docs/preview/control-page-15.png)](docs/preview/control-page-15.png) |

</details>

自动控制原理示例取自已有的两份 Word 定稿，图片由 LibreOffice 渲染。

## 实际效果｜PLC 控制，68 道题

这门课有 **22 道填空、33 道选择、8 道简答和 5 道程序设计**。15 页大纲把题干、参考答案、程序和图放在一起。压到 1 张 A4 后，5 道程序设计题仍然各自带图。

### 五道程序设计题怎么排进三栏？

左栏集中看填空和选择。中栏从简答过渡到星三角启动和两台电机的顺序控制。右栏留给脉冲发生器、生产线计数和三台电机顺序启动，读每道题时都能就近对照程序和图。

[![PLC 控制三栏稿，左栏是填空和选择，中栏有简答和两幅梯形图，右栏有脉冲时序、计数和顺序功能图](docs/preview/plc-sheet.png)](docs/preview/plc-sheet.png)

[放大看三栏内容](docs/preview/plc-sheet.png)　·　[看完整 A4 和页底留白](docs/preview/plc-a4.png)　·　[直接跳到安装](#怎么安装)

### 同一道脉冲题，怎么看程序和时序？

程序设计第 3 题要求输出信号**先低 2 秒，再高 4 秒**，每 6 秒重复一次。看图底部的波形，第 2 秒上升、第 6 秒下降、第 8 秒再次上升。对着这三个时刻，就能检查自己有没有把两个定时器的时间写反。

| 复习大纲 · 第 13 页节选 | 一页纸 · 右栏放大 |
| :--- | :--- |
| [![脉冲发生器原题、输入输出地址、定时器逻辑、梯形图和时序图](docs/preview/plc-steps.png)](docs/preview/plc-steps.png) | [![紧凑稿保留两个定时器的时间、停止复位条件、梯形图和两轮脉冲波形](docs/preview/plc-short.png)](docs/preview/plc-short.png) |
| 逐段解释输出何时变化，写明停止和重新启动时的状态。 | 保留地址、定时参数和波形，遮住程序就能看图练习。 |

<details>
<summary>展开看 PLC 大纲整页，包括填空解析、简答得分点和顺序功能图</summary>

| 第 1 页 · 填空与解析 | 第 10 页 · 简答与评分参考 | 第 15 页 · 三台电机顺序启动 |
| :---: | :---: | :---: |
| [![PLC 大纲首页，填空题逐空作答并解释原因](docs/preview/plc-page-1.png)](docs/preview/plc-page-1.png) | [![PLC 扫描过程、自锁与互锁等简答题的参考答案和评分要点](docs/preview/plc-page-10.png)](docs/preview/plc-page-10.png) | [![三台电机按顺序启动的步骤、输出条件和停止复位图](docs/preview/plc-page-15.png)](docs/preview/plc-page-15.png) |

</details>

PLC 示例取自 Skill 2.0 验收时制作的两份 Word，图片来自当时的 WPS 打印预览。程序图用于课程复习，未在真实 PLC 上运行。

两门课都未实际打印。换字体或办公软件可能改变分页。遇到一页放不下的题库，技能会保留完整题集并说明实际页数。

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

把题库拖进对话，支持 Word（.docx）、PDF、PowerPoint（.pptx）、图片和纯文本。有老师的答案、黑板照片或指定样张，也可以一并附上。手头没有题库？打开[另备的 15 道自编电路题](docs/preview/circuits.txt)，复制题目，粘贴到下面这段话后面。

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
