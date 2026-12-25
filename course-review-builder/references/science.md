# 独立核验

先用原始证据建立题面与课堂口径，另行求解，再压缩。题面里的 checks 数组对两稿同时生效。下面仅说明字段，不得混入真实课程。

```json
{"module":"formula","variable":"I","expression":"U/R","given":{"U":"5 V","R":"10 Ω"},"substitution":"5/10","unit":"A","decimals":1}
```

原题明确写 U=5 V 和 R=10 Ω，或者加 anchors 按各变量给出含值与单位的原句。代入用国际单位制，投影中要保留 I=U/R=5/10=0.5 A。该检查只接受有界算术表达式，不运行文字程序。量纲不符、越界、变量或正负号错配停止。重复符号用于多个工况时，分别列出工况，不能拿不同情形的同名变量硬比。

专业题尽可能在独立 proofs.json 写 schema 为 1、course、items 字典，按题 ID 记录 source（原件摘要）、location、basis、scope、question_hash、approved、checks 与 figures。源清单中设置 require_proofs 为真可禁止缺件降级。摘要由 crb_bank.fingerprint 对核定原题和已核答题卡分别计算，承担过期检测。答案正确性由独立推导和复核提供。图片须保留文件名、尺寸，列明标注和图形区域的 bounds 与对应解码像素 sha256。核对方向、比例、采样点及坐标后才冻结。

| 模块 | 参数与适用边界 |
|---|---|
| formula、circuit、bridge | 直流电阻伏特、欧姆，无负载桥按左上、左下、右上、右下，左中点减右中点。小信号系数限指定差动接线 |
| feedback、stability、locus、bode、slope、response | 以节点方程独立代入。实系数劳斯表特殊行须另核。正增益三极点根轨迹、单零单极加积分的频率响应、标准欠阻尼二阶负反馈。数值抽验不能替代解析恒等证明 |
| plc | 仅教学模型。设定输入输出、时间毫秒、逐扫描期望位和内部状态。覆盖布尔、输出、TON、CTU、初步、SFC 转换、停机和互锁。厂商差异、实际扫描抖动及硬件安全均需另验 |
| signals、thermocouple、strain | 有限实序列线性卷积指定起始序号。测温先冷端补偿再表内插。应变为小变形线弹性 |
| analog、digital | 理想反相放大器给输入、输入电阻、反馈电阻、摆幅，拒绝饱和。逻辑门按变量有序穷举，最多十个输入 |
| motor、rectifier、mcu | 正转电动区按频率、极对数和转速求转差。理想全波整流用峰值和阻性负载。单片机按时钟、分频、秒、位宽算整周期向上溢出装载值 |
| theory | 独立选择键、判断键和逐空序列。简答按核定得分点逐项绑定两种表达，仍要求 Codex 对照原件核查语义 |

在 [专业入口](../scripts/crb_science.py) 的 run 中按需调用 [自控](../scripts/crb_science_control.py)、[PLC](../scripts/crb_science_plc.py) 或 [其他模型](../scripts/crb_science_domains.py)。模型外题型由 Codex 在工作目录独立推导和验算，留存可回放证据。禁止放宽容差迁就错答。
