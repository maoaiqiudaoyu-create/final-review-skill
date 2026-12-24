# 期末快速复习skill

把题库、课堂照片和课件交给 Codex，整理成两份可编辑的 Word。**复习大纲**保留完整题干、选项、答案和推导，**考前一页纸**用 A4 纵向三栏排出题目关键词、短答案和必要步骤。

[下载安装包](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases/latest/download/course-review-builder.zip) · [查看版本](https://github.com/maoaiqiudaoyu-create/final-review-skill/releases) · [制作流程](course-review-builder/references/production.md) · [MIT 许可](LICENSE)

## 从一句话开始

安装后，在课程项目里附上复习题、老师给的答案和必要的课堂图，发送下面这句话。

> $course-review-builder 帮我整理这门课，做一份带解析的大纲和一页纸。老师的答案和推导不一致的地方，请标出条件。

也可以一次只做一件事。

| 你发给 Codex 的话 | 处理方式 |
| --- | --- |
| 帮我生成最终打印版。 | 只做紧凑三栏稿，保留读题必需的图。 |
| 新题库多了哪些题？先别改。 | 对照原题、变式、部分覆盖和缺失项，只在对话里报告。 |
| 只改第 5 题答案，其他别动。 | 核对现稿和手改内容，另存修改副本。 |
| 这道题第一步怎么写？ | 讲题意、第一行、代入方法和容易失分的地方。 |

整理时，Codex 对照原件判断题意、检查答案，脚本核对题数、选项、关键数字和图片，再排版并回读文档。没有老师提供的答案时，推导结果会标成参考答案。关键数字或图像含糊时需要回看原件。

默认把通过检查的成品放在对应课程的 `output/`，过程文件留在 `work/`。单页容不下全部内容时，保留完整题集并说明实际页数。未完成目标软件检查时，文档保留为待核稿。

## 安装到一个课程项目

1. 下载上方 ZIP，解压后找到包含 `SKILL.md` 的整个 `course-review-builder` 文件夹。
2. 把这个文件夹放到课程项目的 `.agents/skills/` 下。最终路径应为 `.agents/skills/course-review-builder/SKILL.md`。已有同名技能时先保留原版，避免直接覆盖个人设置。
3. 用 Codex 打开该课程项目，在新会话中输入 `$course-review-builder`。如果列表里没有它，先检查解压后是否多套了一层文件夹。参见 [Codex 技能目录说明](https://learn.chatgpt.com/docs/build-skills)。

### 文档生成环境

推荐使用 Python 3.12。若 Codex 自带环境已有所需依赖，可以直接使用。需要单独配置时，在含有 `requirements.txt` 和 `course-review-builder/` 的解压目录执行以下命令。下例适用于 macOS。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -B course-review-builder/scripts/crb.py route "帮我整理一下" --context --attachment
```

最后一条命令返回 `"pair"`，表示识别为同时制作两份文档。若使用独立环境，请告诉 Codex 运行脚本时使用该目录下的 `.venv/bin/python`。

| 能力 | 环境与限制 |
| --- | --- |
| 扫描和整理 | 支持 DOCX、PPTX、PDF、常见图片及文本。手写、复杂公式、反馈图等需结合原图核对。 |
| 页面预览 | 需要可从命令行调用的 LibreOffice `soffice`。字体替换可能改变分页。 |
| 照片文字识别 | 可选的本机识别依赖 macOS、Swift 和 Apple Vision。 |
| WPS 实页检查 | 自动化适配 macOS 版 WPS，需要用户授权、Swift 编译器和桌面下的独立工作目录。只操作副本，不发送实体打印任务。 |

Windows 和 Linux 的完整流程尚未验证。默认紧凑稿从 5.5 磅正文开始试排，打印前请在目标设备上检查字号、页边距和公式。建议将课程资料和生成的文档留在自己的课程项目中。分享问题时请使用自编示例，避免上传真实试卷、姓名、学号和批注。

## 开发与验证

从源码仓库根目录运行以下命令。测试只使用临时生成的三道自编题，覆盖请求识别、错误选项、原件变更、文档生成与回读、禁止覆盖。第二行会额外调用 LibreOffice。

```sh
python -B -m unittest discover -s tests -v
CRB_RENDER=1 python -B -m unittest discover -s tests -v
```

- [技能入口](course-review-builder/SKILL.md) 说明何时讲题、查漏、改稿或生成文档。
- [默认排版](course-review-builder/references/defaults.json) 和 [偏好设置](course-review-builder/references/preferences.json) 可按需调整。公开版的课程配置为空。
- [验收规则](course-review-builder/references/quality-gates.md) 区分文件结构、兼容预览、目标应用显示和实际打印。

本项目采用 [MIT 许可](LICENSE)。仓库未附带课程原件、真实题库、历史成品或第三方软件。
