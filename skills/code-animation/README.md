# 代码动画技术资料

独立技能入口已停用。以下资料按需查阅，示例的风格、工具和检查步骤不是项目要求。

- 测拍与歌词定位：`python3 scripts/beat_grid.py 歌曲 --from=秒 --to=秒 --lrc=歌词.lrc`，依赖 ffmpeg、NumPy。先核对节拍倍速和第一拍。
- [渲染、音乐同步和编码](references/production.md)：按时间取帧适合并行或局部重渲染；连续模拟可用固定时间步和状态快照。
- [分镜模板](references/templates.md) · [画面与运动](references/design-rules.md) · [手绘风格示例](references/style-handpainted.md)
- [回看与修订](references/review-loop.md) · [并行与交接](references/agents-and-iteration.md)
- [来源与许可证](references/NOTICE.md)
