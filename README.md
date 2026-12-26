# 期末快速复习skill

Codex 把题库、课件或照片整理成**带解析的大纲**和 **A4 三栏一页纸**，也能把三栏稿做成**三张双面复习卡**。所有成品均可用 Word 编辑。

**[安装](#怎么安装)** · **[使用](#第一次使用)** · **[双面裁切](#双面裁切)** · [单页与大纲](#普通一页纸与大纲) · [下载 ZIP](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip) · [试用题库](docs/preview/circuits.txt) · [v3.1.0](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/tag/v3.1.0)

## 双面裁切

**3.1 新增** · 附上 A4 纵向、等宽三栏的单页 Word，安装后发给 Codex。

```text
$course-review-builder
把这份一页纸做成三栏双面裁切版，保留原格式。
```

得到一份 **2 页 Word**。第 1 页有裁切短线，第 2 页自动反排。沿长边翻转后，正面的「03 公式速记」和背面的「03 计算题」就在同一张卡上。

**正面 · 01 → 02 → 03**

[![双面卡正面，选择题、名词解释、公式速记，上下两侧有灰色裁切短线](docs/preview/duplex-front.png)](docs/preview/duplex-front.png)

**背面 · 03 → 02 → 01**

[![双面卡背面，计算题、简答题、判断题，文字朝上](docs/preview/duplex-back.png)](docs/preview/duplex-back.png)

自编电路题 · WPS 打印预览节选 · 本例每张约 65.5 × 50 mm，卡高随内容调整。点击图片放大。

<details>
<summary>打印设置、适用条件和从题库开始的方法</summary>

- **打印**　A4 纵向，双面长边翻转，每面 1 页，实际大小 100%。关闭适应纸张和多页合一，保持文档原有页序。
- **裁切**　先试印一张，对光确认同编号正背重合、文字朝上，再按正面灰色短线裁切。本例没有实体试印，打印机可能有偏移。
- **原稿**　使用 Word 原生等宽三栏、对称页边距，至少有 6 个能独立移动的完整题组。保留原字号、行距、题内换行和配图。表格模拟分栏、浮动图片或修订记录可能阻止自动转换。
- **只有题库**　附上题库，发送「请整理这份题库，只要双面复习卡」。Codex 会先在工作目录内制作并核对单页。需要同时保留普通版时，发送「按以前的要求整理，另加一份双面裁切版」。
- **验收**　自动核对实页需要 macOS 版 WPS 及本机授权。缺少实显证据时保留待验稿。[查看双面裁切流程](course-review-builder/references/duplex.md)

</details>

## 怎么安装

用 Codex 打开课程文件夹，发送下面这段话。

```text
请从 GitHub 下载并检查最新正式版。
仓库所有者 maoaiqiudaoyu-create
仓库名 final-review-skill
安装包 course-review-builder.zip
将解压出的 course-review-builder
放入本项目的 .agents/skills/ 目录。
不覆盖同名技能，请告诉我缺少哪些依赖。
```

<details>
<summary>从 2.0 或 3.0 升级、手动安装与排查</summary>

**升级到 3.1**　先把旧技能文件夹备份到技能目录以外，再放入新版。保留原有课程文件和工作记录。如果自定义过偏好，逐项对照新版配置迁移。从 2.0 升级时需补装 `numpy` 和 `python-pptx`。3.0 用户无需新增 Python 依赖。

[下载 ZIP](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip) 后解压，把包含 `SKILL.md` 的整个 `course-review-builder` 文件夹复制到课程目录下的 `.agents/skills/`。已有同名目录请先备份，解压包里的 `requirements.txt` 留作安装依赖用。

```text
我的课程/
├── .agents/skills/
│   └── course-review-builder/
│       ├── SKILL.md
│       ├── agents/
│       ├── references/
│       └── scripts/
└── 复习题.docx
```

在同一项目新开会话，输入 `$` 查找 `course-review-builder`。找不到时检查是否多套了一层文件夹。Mac 访达按 `⌘ + Shift + .` 可显示隐藏目录。[查看 Codex 技能目录说明](https://learn.chatgpt.com/docs/build-skills)

</details>

## 第一次使用

普通整理默认交大纲和一页纸。只说「最终打印版」仍只交单页。要做卡片，请明确说「双面裁切版」或「双面卡」。

在同一项目新开会话，附上 Word、PDF、PPTX、照片或文本。也可以复制 [15 道自编电路题](docs/preview/circuits.txt)，粘贴到这段话后面。

```text
$course-review-builder
请把这份题库整理成复习大纲和一页纸。
计算题写清公式、代入和单位，标出疑点。
```

通过检查的 Word 放在课程的 `output/`，试排稿和预览在 `work/`。未完成 WPS 实页核对时会保留待验稿。一页放不下时会保留全部题目并说明页数。

<details>
<summary>更多用法 · 查漏、讲题、改稿和打印</summary>

| 你的目标 | 可以直接发给 Codex 的话 |
| --- | --- |
| 继续上次制作 | 从上次的工作目录继续制作复习大纲和一页纸。 |
| 只做打印稿 | 帮我生成最终打印版，只要 A4 三栏一页纸。 |
| 查新题 | 对比这两份题库，列出新增题和只换了数字的变式，先别改文件。 |
| 学会一道题 | 讲解第 3 道计算题。第一行写什么？如果时间改成 5 分钟，哪一步要变？ |
| 保留手改内容 | 只改大纲第 5 题的答案，另存一份，其他内容和一页纸都别动。 |
| 核对答案 | 核对老师的答案和我的推导，列出结论不同的题和各自的适用条件。 |

</details>

## 普通一页纸与大纲

**3.0 实际效果** · 两份一页纸均为 A4 单面。下图截取 WPS 预览的内容区，点击下方链接查看整页。

| 自动控制原理<br>96 题 · 16 页大纲 | PLC 控制<br>68 题 · 15 页大纲 |
| :---: | :---: |
| [<img src="docs/preview/control-sheet.png" width="340" alt="自动控制原理三栏稿，含方框图、Bode 图和根轨迹，点击放大">](docs/preview/control-sheet.png) | [<img src="docs/preview/plc-sheet.png" width="340" alt="PLC 三栏稿，含梯形图、时序图和顺序功能图，点击放大">](docs/preview/plc-sheet.png) |
| [大纲节选](docs/preview/control-steps.png) · [完整 A4](docs/preview/control-a4.png) | [大纲节选](docs/preview/plc-steps.png) · [完整 A4](docs/preview/plc-a4.png) |

<details>
<summary>自动控制原理 · 方框图、Bode 图与根轨迹</summary>

### 实际效果｜自动控制原理，96 道题

30 道选择、25 道填空、5 道简答、6 道计算、30 道判断。计算第 6 题的取样点 X 在 G₄ 之前。大纲解释它为什么影响答案，一页纸把这个条件标在图旁边。

| 复习大纲 · 第 13 页节选 | 一页纸 · 右栏放大 |
| :--- | :--- |
| [![大纲逐步辨认反馈点、列节点方程、消去中间量，并说明易错点](docs/preview/control-steps.png)](docs/preview/control-steps.png) | [![紧凑稿保留取样点 X、三路负反馈结构图、三步推导和结论](docs/preview/control-short.png)](docs/preview/control-short.png) |
| 从反馈点开始，列方程、消去中间量，最后解释为什么不能把三个回路的分母直接相乘。 | 保留结构图、节点方程和化简结果。遮住绿色答案，就能对着图自己重做。 |

| 第 1 页 · 选择题与逐题解析 | 第 11 页 · 方框图与 Bode 图 | 第 12 页 · 根轨迹与稳定范围 |
| :---: | :---: | :---: |
| [![大纲首页，含题量、选择题答案和逐题解析](docs/preview/control-page-1.png)](docs/preview/control-page-1.png) | [![Bode 幅频曲线、分段渐近线与下一题的根轨迹推导](docs/preview/control-page-11.png)](docs/preview/control-page-11.png) | [![根轨迹、分离点、虚轴交点和稳定范围](docs/preview/control-page-12.png)](docs/preview/control-page-12.png) |

第 13 页还保留了稳态误差题的两种结论。用课堂公式可算出 1/8，但该系统闭环不稳定，实际误差不收敛。

</details>

<details>
<summary>PLC 控制 · 梯形图、时序图与顺序功能图</summary>

### 实际效果｜PLC 控制，68 道题

22 道填空、33 道选择、8 道简答、5 道程序设计。每道程序设计题都保留了配图。第 3 题要求先低 2 秒、再高 4 秒，可以对着波形检查两个定时器的时间有没有写反。

| 复习大纲 · 第 13 页节选 | 一页纸 · 右栏放大 |
| :--- | :--- |
| [![脉冲发生器原题、输入输出地址、定时器逻辑、梯形图和时序图](docs/preview/plc-steps.png)](docs/preview/plc-steps.png) | [![紧凑稿保留两个定时器的时间、停止复位条件、梯形图和两轮脉冲波形](docs/preview/plc-short.png)](docs/preview/plc-short.png) |
| 逐段解释输出何时变化，写明停止和重新启动时的状态。 | 保留地址、定时参数和波形，遮住程序就能看图练习。 |

| 第 1 页 · 填空与解析 | 第 10 页 · 简答与评分参考 | 第 15 页 · 三台电机顺序启动 |
| :---: | :---: | :---: |
| [![PLC 大纲首页，填空题逐空作答并解释原因](docs/preview/plc-page-1.png)](docs/preview/plc-page-1.png) | [![PLC 扫描过程、自锁与互锁等简答题的参考答案和评分要点](docs/preview/plc-page-10.png)](docs/preview/plc-page-10.png) | [![三台电机按顺序启动的步骤、输出条件和停止复位图](docs/preview/plc-page-15.png)](docs/preview/plc-page-15.png) |

原资料标有 74 题，其中 6 道程序设计题缺少完整题干。两份文档均收录可核实的 68 题。PLC 程序仅作教学示例，未在真实硬件上运行。

</details>

两门课均用 3.0.0 重新生成。页数来自 macOS 版 WPS 打印预览，未实际打印。

## 常见问题

<details>
<summary>参考答案与打印注意事项</summary>

**没有标准答案也能用吗？** 可以。Codex 会根据题干推导并标成参考答案。脚本会对照已整理的原题清单检查漏题、选项和关键数字，专业结论仍建议对照教材或老师的讲解。手写数字、正负号和复杂图示尽量提供清晰原图。

**打印前要看什么？** 紧凑稿默认从 5.5 磅正文开始试排。先在要打印的软件里确认实际页数、字号、页边距和公式。如果字太小，可以直接说「把字号调大，保留全部题目，需要时可以分成两页」。

</details>

<details>
<summary>运行环境 · Python、LibreOffice 和 WPS</summary>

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
python -m pip install \
  -r requirements.txt
cd course-review-builder/scripts
python -B crb.py route "整理题库" \
  --context --attachment
```

返回 `"pair"` 表示脚本能识别制作两份文档的请求。请告诉 Codex 使用该解压目录下的 `.venv/bin/python` 运行脚本，并保留这个环境。

</details>

<details>
<summary>开发者文档和测试命令</summary>

[技能入口](course-review-builder/SKILL.md) · [自动制作与恢复](course-review-builder/references/automation.md) · [核对题库与局改](course-review-builder/references/delta.md) · [专业复算](course-review-builder/references/science.md) · [制作流程](course-review-builder/references/production.md) · [排版参数](course-review-builder/references/defaults.json) · [偏好设置](course-review-builder/references/preferences.json) · [验收规则](course-review-builder/references/quality-gates.md)

在源码仓库根目录运行。测试使用自编资料，覆盖任务范围、中断续做、选项换序、单位复算、课件清点、课程偏好隔离、双稿生成和回读。第二条命令还会调用 LibreOffice。

```sh
python -B -m unittest \
  discover -s tests -v
CRB_RENDER=1 python -B -m unittest \
  discover -s tests -v
```

</details>

---

[版本记录](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases) · [MIT 许可](LICENSE) · [反馈问题](https://github.com/maoaiqiudaoyu-create/final-review-skill/issues) 时请使用自编示例，避免公开真实试卷、姓名、学号和批注。
