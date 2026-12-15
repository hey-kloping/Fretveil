<h1 align="center"><img src="static/mark.svg" width="36" alt=""> Fretveil</h1>

<p align="center"><strong>把一段演奏变成能听、能改、能跟弹的谱。</strong></p>

<p align="center">
  <b>简体中文</b> · <a href="README.en.md">English</a>　│　
  <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Fretveil.zip"><b>下载 Fretveil</b></a> ·
  <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Band-Example.gp">示例总谱</a> ·
  <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Band-Example.mp4">24 秒练习视频</a>
  &nbsp; <a href="https://ifdian.net/a/heykloping"><img src="media/support/afdian.svg" align="center" width="132" alt="在爱发电支持 Fretveil"></a>
</p>

**Fretveil 是一款在本机运行的自动扒谱和跟练工具。** 拖入音频、视频，或粘贴 YouTube、B 站链接，就能把吉他独奏扒成六线谱，也能从乐队现场中分出吉他、贝斯、鼓和键盘，生成各声部的乐谱和整首歌的和弦进行。

原曲、指板和乐谱同步播放。也可以直接导入 **MIDI**，在谱面上选音、拖动改谱，导出 **Guitar Pro 8 乐谱、MusicXML、MIDI、总谱与分谱 PDF、简谱 PDF**。录音项目还可生成 **1080p 跟练视频**。

![现场吉他半速回放，指板和六线谱同步显示推弦、回落与颤音](media/live-bends.gif)

## 安装与启动

**让 Agent 帮你安装**　把下面这句话发给能在本机执行命令的 Agent。它会按照[安装技能](skills/install-fretveil/SKILL.md)完成部署。

```text
请按 https://github.com/hey-kloping/Fretveil 仓库里的 skills/install-fretveil/SKILL.md
在本机安装 Fretveil 完整版，运行自检，成功后打开应用。
```

**运行环境**　64 位 Python 3.12、Node.js 22 或更高版本、npm、FFmpeg 8、ffprobe 和 curl。已在 Apple Silicon Mac 上验证。无需 API 密钥，也无需预装 Guitar Pro。

<details>
<summary><b>手动安装 · 独奏轻量版 · 升级</b></summary>

[下载并解压](https://github.com/hey-kloping/Fretveil/releases/latest/download/Fretveil.zip)，在 `deploy.py` 所在目录运行以下命令。Windows 用 `py -3.12` 替换 `python3.12`。

```sh
python3.12 deploy.py install
python3.12 deploy.py start
```

安装自检通过后会显示 `Fretveil OK`。启动后打开终端打印的本机地址。下次只需执行第二条命令。端口被占用时追加 `--port 0`，按 <kbd>Ctrl</kbd> + <kbd>C</kbd> 停止。

- **只扒吉他独奏**　第一条命令改用 `python3.12 deploy.py install --solo`，跳过 PyTorch 和乐队模型。以后重跑完整安装即可启用乐队模式。
- **用 Conda 准备环境**　运行 `conda create -n fretveil -c conda-forge python=3.12 nodejs=22 ffmpeg=8 curl` 和 `conda activate fretveil`，上面的命令改用 `python`。FFmpeg 需支持 libx264、AAC 和 showfreqs。
- **升级和备份**　保留 `projects/`，更新代码后重跑安装命令。安装和导入链接需要联网，本地文件可离线分析。

</details>

**第一次试用**　拖入文件或直接粘贴链接，选择 **Solo guitar** 或 **Band**。只想练一段？在 **Start / End** 填好起止时间，再点击 **Download & transcribe** 或 **Transcribe recording**。出谱后默认自动回放。

## 从听清一轨，到弹顺一句

<table>
  <tr>
    <td colspan="2" valign="top">
      <strong>听出一个错音，顺手就能改</strong>
      <p>点 <b>Score editor</b>，在五线谱、六线谱或简谱选音。拖动下方音块改音高和起拍，拉右边缘调时长。用 <b>Original / Score / Solo</b> 对照原录音、合成总谱和单声部。<a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Studio-Example.mid">下载五声部 MIDI 试一试</a></p>
      <p><b>一轨一音色</b>　用 <b>Part sound</b> 把钢琴换成电钢琴，或给两把吉他分别配上钢弦和清音电吉他。<a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Instrument-Preview.mp3">听 12 秒合奏</a> · <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Instrument-Preview.mid">下载同一段 MIDI</a></p>
      <img src="media/score-editor.png" width="100%" alt="选中钢琴谱上的 E4，卷帘窗中同一音符和右侧时值、力度同步显示">
      <p>框选一段可以复制、移调或量化。草稿自动保存在本机。点 <b>Save version</b> 保存所有声部，再用 <b>Export</b> 导出。<b>Versions</b> 可以回到旧稿。</p>
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <strong>单独听清第二把吉他</strong>
      <p>打开 <b>Solo</b>，在同一小节切换声部。听听两把吉他怎么配合，再换到贝斯、鼓或键盘。</p>
      <p>切到鼓轨，在 <b>鼓谱 / Grid</b> 之间切换。手奏符干向上，脚奏符干向下。点 <b>Export → Drum sheet</b> 下载带图例的五线鼓谱 PDF。</p>
      <img src="media/solo-the-band.gif" width="100%" alt="切换五个声部，分别查看吉他与贝斯六线谱、鼓点和键盘音符">
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <strong>从六线谱切到简谱</strong>
      <p>选中吉他、贝斯或键盘，点 <b>简谱</b> 即可跟着原曲读数字。调号可自动估算或手选，切换时原曲音高不变。 <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Jianpu-Example.pdf">下载示例简谱（PDF）</a></p>
      <img src="media/jianpu.png" width="100%" alt="第一把吉他的简谱，显示调号、和弦、八度点与当前拍">
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="media/chord-chart.png" width="100%" alt="和弦进行表标出每次变化的时间和小节号"><br>
      <strong>从和弦跳回原曲</strong>
      <p>点一个和弦就能听到它出现的位置。按 <kbd>L</kbd> 循环这一小节，练熟再往下走。</p>
    </td>
    <td width="50%" valign="top">
      <img src="media/bend-list.png" width="100%" alt="推弦列表显示音程、回落、颤音和弦品位置"><br>
      <strong>推了半音还是全音？</strong>
      <p>在技巧列表中点选推弦，放慢回听，对照箭头看哪里推起、保持和回落。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="media/neck-position.png" width="100%" alt="把第 12 至 16 小节的指法调整到第 7 品附近"><br>
      <strong>给整句换个把位</strong>
      <p>选中第 12 至 16 小节，把目标设在第 7 品附近。音高不变，指法重新安排。</p>
    </td>
    <td width="50%" valign="top">
      <img src="media/edit-note.png" width="100%" alt="逐音编辑弦、品、持续拍数和击弦标记"><br>
      <strong>逐音修改弦品和时值</strong>
      <p>在 <b>Edit tab</b> 点品号，改指法、时值或技巧标记。保存副本，随时回看原稿。</p>
    </td>
  </tr>
</table>

## 仍在开发中

Fretveil 生成的是**可编辑的乐谱初稿**。建议对照原录音校谱，尤其留意以下几处。

- **分轨**　两把吉他在立体声里位置太近时，可能串音或合并成一轨。公开版只自动转写器乐声部，首图中的人声与和声来自单独制作的示例。
- **指法与节奏**　看不清指板时会从声音推断把位。同音异弦、推弦幅度、密集和弦的时值都可能需要手动调整。
- **Sibelius**　在 **Export → MusicXML · Sibelius** 下载总谱、当前分谱或 ZIP。解压后用 **File → Open** 打开 `.musicxml`。仅在其他读谱引擎做过回读测试。和弦用文本标注，指法和推弦等细节请保留 Guitar Pro 版本。
- **MIDI**　支持 0 / 1 型文件，最多 4 MB、16 个声部、20 分钟。暂不支持变拍号。音符以每四分音符 480 tick 保存，复杂节奏在印刷谱中可能简化。合成试听用于校音，音色、踏板和部分控制器效果与原工程可能有差别。
- **输入与平台**　单文件上限 4 GB，每次最多分析 20 分钟。受登录、地区或站点限制的链接可能无法读取。Windows x64 和 Linux x86-64 尚未实机验证。

欢迎在 [Issues](https://github.com/hey-kloping/Fretveil/issues) 留下出错的小节、时间点和你听到的弹法。

<details>
<summary>支持的链接、开源依赖与演示素材</summary>

支持 YouTube、哔哩哔哩（含 b23.tv 和分 P）、Vimeo、SoundCloud 单曲及 HTTPS 音视频直链。平台链接由 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 读取。请仅导入有权下载的公开素材。

MIDI 试听使用 [SpessaSynth Core](https://github.com/spessasus/spessasynth_core)。安装时自动下载并校验 S. Christian Collins 的 [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS)（约 31 MB，[许可说明](https://github.com/mrbumpy409/GeneralUser-GS/blob/main/documentation/LICENSE.txt)），之后可离线播放。下载失败时自动使用 alphaTab 随附的 Sonivox。编辑器底部显示当前音源。旧 MIDI 项目点 **Save version** 可用新音源重新生成试听。导出的 MIDI 保存乐器编号，外部播放器的音色可能不同。

MIDI 读写使用 [Mido](https://github.com/mido/mido)，总谱排版使用 [alphaTab](https://github.com/CoderLine/alphaTab) 和 [SVG-to-PDFKit](https://github.com/alafr/SVG-to-PDFKit)。音符识别使用 [Basic Pitch](models/BASIC-PITCH.md)，分轨使用 [Demucs](models/demucs/README.md)，简谱排版使用 [PDFKit](https://github.com/foliojs/pdfkit)，Guitar Pro 导出使用 [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) 和 [alphaTab](https://github.com/CoderLine/alphaTab)。现场演示和推弦截图经过人工校对。分轨演示和下载样例使用原创器乐录音。

</details>

<h2 align="center">支持 Fretveil</h2>

<div align="center">
  <p>用 Fretveil 扒出了喜欢的歌？欢迎在<a href="https://ifdian.net/a/heykloping"><b>爱发电</b></a>请我喝杯咖啡。<br>
  你的支持能帮我测试新的分轨和扒谱方法。</p>
  <table>
    <tr>
      <td align="center" width="33%">
        <a href="https://ifdian.net/a/heykloping/plan"><img src="media/support/soda.webp" width="172" alt="印着黄色闪电的蓝色像素汽水罐"><br><b>快乐水</b></a><br>¥5 / 月
      </td>
      <td align="center" width="33%">
        <a href="https://ifdian.net/a/heykloping/plan"><img src="media/support/coffee.webp" width="172" alt="带代码符号和爱心拉花的像素咖啡杯"><br><b>咖啡</b></a><br>¥18 / 月
      </td>
      <td align="center" width="33%">
        <a href="https://ifdian.net/a/heykloping/plan"><img src="media/support/rocket.webp" width="172" alt="飞向星空的粉白像素火箭"><br><b>好奇心</b></a><br>¥50 / 月
      </td>
    </tr>
  </table>
  <p>赞助完全自愿。只想支持一次，选 1 个月即可。也可以<a href="https://ifdian.net/a/heykloping/plan">自选金额 ↗</a></p>
</div>
