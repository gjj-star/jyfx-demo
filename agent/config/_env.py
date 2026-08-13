# -*- coding: utf-8 -*-
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

if getattr(sys, 'frozen', False):
    ROOT = Path(sys._MEIPASS)
else:
    ROOT = Path(__file__).resolve().parent.parent.parent

load_dotenv(ROOT / ".env")

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
BU_NAME = os.getenv("BU_NAME", "待导入")
TARGET_NET_MARGIN = float(os.getenv("TARGET_NET_MARGIN", "15"))

# 动态：上传的数据存在 uploads/，输出到 outputs/
DEFAULT_UPLOAD_DIR = ROOT / "uploads"
DEFAULT_DATA_DIR = ROOT / "uploads"   # 上传后即为数据目录
DEFAULT_OUT_DIR = ROOT / "outputs"
