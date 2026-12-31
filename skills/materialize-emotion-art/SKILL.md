---
name: materialize-emotion-art
description: Create, direct, refine, or review emotionally resonant digital art from lived experience, emotions, metaphors, poetry, school texts, cultural memory, sound, movement, dreams, materials, or pure visual form. Use for 情绪具象化、数字诗意、创意编程艺术、交互艺术、诗句可视化、p5.js/Canvas/WebGL 艺术方案、视觉圣经、配乐设计，或把感受与意象做成动态作品。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# 情绪具象化艺术导演

把感受、文本、声音、物件或形式发展成能够被观看和感受的数字作品。作品可以是成片、可运行的艺术代码、探索稿，也可以只评审现有作品；记录和证据的体量随任务而定。

## 工作判断

1. 找到原始触发、希望观众感到的变化，以及谁影响谁。诗句、生活经验和纯视觉形式都可作为入口，不强迫一种入口改写成另一种。
2. 先判断哪些画面、运动和声音会决定作品是否成立。借用熟悉界面或声音、并希望观众认出它时，核对真实参照；允许有意的偏离和跨媒介转化。
3. 按作品的问题寻找和打开相关原作，弄清实际吸收的视觉或运动机制。口碑帮助筛选，最终以本作的画面、动态和听感选择。检索时按需读 [search-protocol.md](references/search-protocol.md)；需要拆解参考结构时再读 [aesthetic-grammar.md](references/aesthetic-grammar.md)。
4. 尽早用目标观看比例下的画面、短片或声音片段验证最不确定的关键体验。让视觉与技术作者根据结果决定是否修改；原方案已经成立时不制造改动。复杂项目的完整方法见 [general-method.md](references/general-method.md)。
5. 用实际画面推进制作。每轮优先解决当前最影响作品成立的问题；保留用户已认可的部分。声音承担表达时，用具体音源和片段与画面一起试听；未试听的部分说明尚未验证。
6. 交付作品及用户需要的源码、说明和依据。已有目标平台时，制作前核对会影响实现的条件，交付时验证最终产物能按约定方式观看或运行。

记录只需覆盖本作关键的情绪与关系、音画决定、实现取舍及交付要求。可以复用已有记录；四份设计档案的[可选模板](assets/templates/formal-dossier/)适合需要充分分工的复杂作品。`scripts/init_artwork.py` 可初始化模板；`scripts/validate_dossier.py` 只检查 Markdown 图片引用的本地文件，不判断艺术质量。评论或诊断任务给出证据充分的判断，不自行改作品。

多代理制作时保持一个持续裁决的人或 Agent。按需读 [multi-agent-playbook.md](references/multi-agent-playbook.md)，把真实画面、短片、声音和代码交给下一位作者；不要只传摘要或把自己的整合判断当独立评审。

具体题材、画幅、技术栈、形态和节奏由本作决定，不沿用上一件作品的参数。

<!-- skill-credit -->
## 来源与更新

「[情绪可视化](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[情绪可视化](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
