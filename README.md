<h1 align="center"><img src="static/mark.svg" width="36" alt=""> Fretveil</h1>

<p align="center"><strong>把一段演奏变成能跟弹、能修改的 Guitar Pro 乐谱。</strong><br>
拖入音视频，或粘贴 YouTube、B 站链接。分轨听、逐音改，跟着动态指板练习。</p>

<p align="center">
  <b>简体中文</b> · <a href="README.en.md">English</a>　│　
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Fretveil.zip"><b>下载 Fretveil</b></a> ·
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Band-Example.gp">示例总谱</a> ·
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Band-Example.mp4">24 秒练习视频</a>
</p>

![现场电吉他半速回放，动态指板和六线谱同步显示推弦、回落与颤音](media/live-bends.gif)

## 从链接开始跟弹

1. 直接粘贴链接（<kbd>⌘</kbd> / <kbd>Ctrl</kbd> + <kbd>V</kbd>），或拖入本地视频、音频。
2. 选 **Solo guitar** 或 **Band**。想练一段独奏？在 **Start / End** 填入起止时间。
3. 点击 **Download & transcribe**（本地文件选 **Transcribe recording**）。默认打开 **Play when ready**，出谱后自动回放。

## 单独听清第二把吉他

从一段立体声录音中分出五条声部。点亮 **Solo**，在两把吉他、贝斯、鼓和键盘之间切换，听同一小节里每件乐器弹了什么。

![在五条分轨之间切换，查看吉他与贝斯谱、鼓点和键盘音符](media/solo-the-band.gif)

## 从一个和弦，找到一个音

点和弦跳到原演奏，按 <kbd>L</kbd> 循环这一小节。在 **Edit tab** 里点一个音，改弦品、时值、击弦或推弦。保存副本，原稿保留。

<p align="center">
  <img src="media/chord-chart.png" width="49%" alt="带时间和小节号的和弦进行">
  <img src="media/edit-note.png" width="49%" alt="调整弦、品、击弦和持续拍数">
</p>

**导出**　Guitar Pro 8 总谱与分谱（`.gp`） · `.gp5` · 1080p 练习视频 · 分轨 WAV · 和弦与音符 CSV

## 在本机运行

准备 **64 位 Python 3.12、Node.js 22、npm、FFmpeg 8、ffprobe 和 curl**。[下载并解压](https://github.com/YangLiu14/Fretveil/releases/latest/download/Fretveil.zip)，在 `deploy.py` 所在目录运行以下命令。

```sh
python3.12 deploy.py install
python3.12 deploy.py start
```

Windows 用 `py -3.12` 替换 `python3.12`。看到 `Fretveil OK` 后，打开终端打印的本机地址。安装和导入链接需要联网，本地文件可离线分析。录音和乐谱保存在本机，无需 API 密钥。

<details>
<summary><b>轻量安装、环境准备与常见问题</b></summary>

- 从旧版升级时，保留 `projects/`，更新代码后重跑安装命令，以安装链接导入依赖。
- 只扒独奏时，第一条命令改用 `python3.12 deploy.py install --solo`，跳过 PyTorch 和乐队模型。之后重跑完整安装即可启用乐队模式。
- 用 Conda 准备依赖时，可执行 `conda create -n fretveil -c conda-forge python=3.12 nodejs=22 ffmpeg=8 curl` 和 `conda activate fretveil`，再将以上命令中的解释器换成 `python`。FFmpeg 需支持 libx264、AAC 和 showfreqs。
- 安装会在 `.venv` 中配置依赖，用合成琶音自检。以后只需执行 `start`，端口被占用时追加 `--port 0`，按 <kbd>Ctrl</kbd>＋<kbd>C</kbd> 停止。备份项目请复制 `projects/`。
- 已在 Apple Silicon Mac 上验证。Windows x64 和 Linux x86-64 尚未实机验证。Guitar Pro 8 用于打开导出文件，转谱时无需安装。

</details>

<details>
<summary><b>识别范围与素材来源</b></summary>

支持 YouTube、哔哩哔哩（含 b23.tv 和分 P）、Vimeo、SoundCloud 单曲及 HTTPS 音视频直链。平台链接由 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 读取。请仅导入有权下载的公开素材。登录限制、地区限制或站点拦截可能导致下载失败，可改用本地文件。

单文件最大 4 GB，每次分析最长 20 分钟。看不清指板时可按声音推断把位。两把吉他声像重叠时可能合并成一轨。请对照原录音校对弦品、技巧和和弦。此版本自动转写器乐声部。

音符识别使用 [Basic Pitch](models/BASIC-PITCH.md)，分轨使用 [Demucs](models/demucs/README.md)，Guitar Pro 导出使用 [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) 和 [alphaTab](https://github.com/CoderLine/alphaTab)。首图展示人工校对过的现场演奏片段。分轨演示和下载样例使用原创器乐录音。

</details>
