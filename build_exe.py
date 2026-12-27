#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 quark_gui.py 打包成单文件 exe：双击即用，无需 Python 或 bat。"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CMD = [
    sys.executable, "-m", "PyInstaller",
    "--onefile", "--noconsole", "--clean",
    "--name", "网盘直链下载器",
    "--hidden-import", "requests",
    "--hidden-import", "i18n",
    "--hidden-import", "share_utils",
    "--hidden-import", "baidu_login",
    "--exclude-module", "cryptography",
    "--exclude-module", "setuptools",
    "--exclude-module", "wheel",
    "--exclude-module", "pytest",
    "--distpath", HERE,
    "--workpath", os.path.join(HERE, "_build"),
    "--specpath", os.path.join(HERE, "_build"),
    os.path.join(HERE, "quark_gui.py"),
]

if __name__ == "__main__":
    # 固定参数列表 + shell=False，不接受任何外部输入，避免命令注入
    raise SystemExit(subprocess.run(CMD, cwd=HERE, shell=False, check=False).returncode)
