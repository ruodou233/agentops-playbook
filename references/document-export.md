# 文档导出：docx 转 PDF

本机用 LibreOffice 导出，路径和字体目录都非标准，照下面写：

```bash
XDG_CACHE_HOME=/tmp/lo/cache ~/Applications/LibreOffice.app/Contents/MacOS/soffice \
  -env:UserInstallation=file:///tmp/lo/p1 --headless --convert-to pdf --outdir <输出目录> <文件.docx>
```

要补字体时放进 `~/Applications/LibreOffice.app/Contents/Resources/fonts/truetype`，这台机器的 PingFang SC、Helvetica Neue 在那里。
