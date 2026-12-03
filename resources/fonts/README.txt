把任意中文 .ttf / .ttc 字体放进这个目录，画面里的中文标签会优先使用它。

什么时候需要：
- Linux / WSL 没有安装中文字体时，PIL 画出来的中文会变成方框（□□□）。
  可以先试 `sudo apt install -y fonts-noto-cjk`；
- 或者直接把 Windows 的 msyh.ttc / simhei.ttf 拷进来（注意字体版权）。
