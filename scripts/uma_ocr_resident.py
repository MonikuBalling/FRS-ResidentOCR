# -*- coding: utf-8 -*-
"""
UmaSkillFactor 専用 軽量・常駐型 OCR ツール (IP紐づけ自動アップロード対応)
- 画面を軽量間隔で監視し、育成完了・殿堂入り詳細画面から
  「殿堂入りウマ娘の因子」「G1出走数・勝利数・出走レース」「ファン数」を自動抽出
- 結果を https://umaskillfactor.pages.dev/api/runners (save_ip_ocr_vault) へ自動送信
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime

API_URL = os.environ.get("UMA_OCR_API_URL", "https://umaskillfactor.pages.dev/api/runners")
POLL_SEC = float(os.environ.get("UMA_OCR_POLL_SEC", "2.5"))
APP_VERSION = "2026-12-04-r3"
RELEASE_API = "https://api.github.com/repos/MonikuBalling/FRS-ResidentOCR/releases/latest"

G1_RACES = [
    "フェブラリーS", "高松宮記念", "大阪杯", "桜花賞", "皐月賞", "天皇賞(春)",
    "NHKマイルC", "ヴィクトリアマイル", "オークス", "日本ダービー", "安田記念", "宝塚記念",
    "スプリンターズS", "秋華賞", "菊花賞", "天皇賞(秋)", "エリザベス女王杯", "マイルCS",
    "ジャパンC", "チャンピオンズC", "阪神JF", "朝日杯FS", "有馬記念", "ホープフルS",
    "東京大賞典", "帝王賞", "JBCクラシック", "JBCスプリント", "JBCレディスクラシック"
]


def detect_fav_icon(pil_img):
    """殿堂入り詳細画面の右上にあるお気に入り（保存）アイコンの色特徴からマークを推定"""
    try:
        w, h = pil_img.size
        # 画面右上のアイコン領域をサンプリング
        crop = pil_img.crop((int(w * 0.78), int(h * 0.08), int(w * 0.94), int(h * 0.22))).resize((16, 16))
        px = list(crop.getdata())
        r_avg = sum(p[0] for p in px) / len(px)
        g_avg = sum(p[1] for p in px) / len(px)
        b_avg = sum(p[2] for p in px) / len(px)
        # 彩度が高い色があればマークありと判定
        if r_avg > g_avg + 35 and r_avg > b_avg + 35:
            return "❤️" if g_avg < 120 else "🥕"
        if g_avg > r_avg + 20 and g_avg > b_avg + 20:
            return "🍀"
        if r_avg > 180 and g_avg > 150 and b_avg < 130:
            return "⭐"
        if b_avg > r_avg + 25:
            return "💎"
        return ""
    except Exception:
        return ""


def parse_ocr_payload(text: str, fav_icon: str = ""):
    if not text or not text.strip():
        return None
    norm = text.replace("\u3000", " ")
    # ファン数抽出
    fan_m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{5,10})\s*人", norm)
    fans = int(fan_m.group(1).replace(",", "")) if fan_m else 0

    # G1出走・勝利数・レース名抽出
    g1_races = [r for r in G1_RACES if r in norm]
    win_m = re.search(r"(\d+)\s*戦\s*(\d+)\s*勝", norm)
    runs_cnt = int(win_m.group(1)) if win_m else len(g1_races)
    wins_cnt = int(win_m.group(2)) if win_m else 0

    # 因子抽出
    factors = re.findall(r"([^\s\n]+?[★☆][1-3])", norm)

    # 5ステータス抽出（スピード/スタミナ/パワー/根性/賢さ）
    stats = {}
    for k in ["スピード", "スタミナ", "パワー", "根性", "賢さ"]:
        sm = re.search(rf"{k}\s*[:：]?\s*(\d{{3,4}})", norm)
        if sm:
            stats[k] = int(sm.group(1))

    # 評価点抽出
    eval_m = re.search(r"評価点\s*[:：]?\s*(\d{1,3}(?:,\d{3})+|\d{4,6})", norm)
    eval_pt = int(eval_m.group(1).replace(",", "")) if eval_m else 0

    # 馬場・距離・脚質適性抽出
    apts = {}
    for k in ["芝", "ダート", "短距離", "マイル", "中距離", "長距離", "逃げ", "先行", "差し", "追込"]:
        am = re.search(rf"{k}\s*([SABCDEFG])(?:\b|\s|$)", norm)
        if am:
            apts[k] = am.group(1)

    if fans <= 0 and not g1_races and not factors and not stats:
        return None

    ym = datetime.now().strftime("%Y-%m")
    ymd = datetime.now().strftime("%Y-%m-%d")
    return {
        "hallRecord": {
            "id": f"res_{int(time.time())}",
            "dateStr": ymd,
            "favIcon": fav_icon,
            "evalPt": eval_pt,
            "stats": stats,
            "apts": apts,
            "fans": fans,
            "g1Runs": runs_cnt,
            "g1Wins": wins_cnt,
            "g1Races": g1_races[:20],
            "factors": factors[:30],
            "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        },
        "ym": ym,
        "fans": fans
    }


def run_windows_ocr(image_path: str) -> str:
    """Windows 10/11 標準OCR (Windows.Media.Ocr) を呼び出して超軽量・高速に文字認識"""
    import subprocess
    ps_script = f"""
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
    function Await($WinRtTask, $ResultType) {{
        $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
        $netTask = $asTask.Invoke($null, @($WinRtTask))
        $netTask.Wait(-1) | Out-Null
        return $netTask.Result
    }}
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{image_path}')) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $lang = [Windows.Globalization.Language]::new('ja-JP')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    if (-not $engine) {{ $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }}
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $res.Text
    """
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    p = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True, text=True, encoding="utf-8", errors="ignore", startupinfo=startupinfo, timeout=12
    )
    return p.stdout or ""


def is_transfer_screen(text: str) -> bool:
    """移籍ボタンを押して『移籍が完了した』と確実に判断できる画面のみ検知（確認画面だけでは消さない）"""
    flat = re.sub(r"\s+", "", text or "")
    return bool(re.search(r"移籍が完了しました|移籍完了|サポートPtを獲得しました|獲得サポートPt", flat))


def delete_from_site(fans: int = 0):
    payload = {"action": "delete_ip_ocr_record", "fans": fans}
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "UmaSkillFactor-ResidentOCR/1.0"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_to_site(parsed):
    payload = {
        "action": "save_ip_ocr_vault",
        "hallRecords": [parsed["hallRecord"]],
        "monthlyFans": {
            parsed["ym"]: {
                "total": parsed["fans"],
                "addDelta": parsed["fans"] if parsed["fans"] > 0 else 0,
                "addRuns": 1
            }
        }
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "UmaSkillFactor-ResidentOCR/1.0"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def create_rainbow_horseshoe_icon():
    """ゲーム内の『虹蹄鉄』アイコン（透過済み64x64）を返す"""
    import base64, io
    from PIL import Image
    b64 = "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"
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")


def start_tray_icon_if_available():
    try:
        import pystray
        import threading
        icon_img = create_rainbow_horseshoe_icon()
        icon = pystray.Icon("UmaSkillFactorOCR", icon_img, "UmaSkillFactor 常駐OCR (稼働中)")
        t = threading.Thread(target=icon.run, daemon=True)
        t.start()
        return icon
    except Exception:
        return None


class ResidentStatusGui:
    """黒い画面なしの親しみやすいシンプルUI (tkinter)"""
    def __init__(self):
        import tkinter as tk
        from tkinter import ttk
        self.tk = tk
        self.root = tk.Tk()
        self.root.title(f"うまむすめ記録サポーター v{APP_VERSION}")
        self.root.geometry("360x240")
        self.root.configure(bg="#fffbf5")
        self.root.resizable(False, False)
        try:
            from PIL import ImageTk
            self._icon_photo = ImageTk.PhotoImage(create_rainbow_horseshoe_icon())
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        self.paused = False
        self.stopped = False

        self.lbl_state = tk.Label(
            self.root, text="🌱 じゅんび中...", font=("Yu Gothic UI", 12, "bold"),
            fg="#15803d", bg="#fffbf5", anchor="w"
        )
        self.lbl_state.pack(fill="x", padx=16, pady=(14, 6))

        self.prog = ttk.Progressbar(self.root, mode="determinate", maximum=100, value=0)
        self.prog.pack(fill="x", padx=16, pady=4)

        self.lbl_stats = tk.Label(
            self.root, text="きょうの記録: 0回 ｜ ファン数: -", font=("Yu Gothic UI", 9),
            fg="#57534e", bg="#fffbf5", anchor="w"
        )
        self.lbl_stats.pack(fill="x", padx=16, pady=4)

        self.txt_log = tk.Text(
            self.root, height=4, font=("Yu Gothic UI", 9),
            bg="#f5f5f4", fg="#292524", bd=0, padx=8, pady=6
        )
        self.txt_log.pack(fill="both", expand=True, padx=16, pady=6)

        btn_frame = tk.Frame(self.root, bg="#fffbf5")
        btn_frame.pack(fill="x", padx=16, pady=(0, 12))
        self.btn_pause = tk.Button(
            btn_frame, text="⏸️ 一時停止", command=self.toggle_pause,
            bg="#e7e5e4", fg="#292524", bd=0, padx=10, pady=5, font=("Yu Gothic UI", 9, "bold")
        )
        self.btn_pause.pack(side="left")
        self.btn_update = tk.Button(
            btn_frame, text="🔄 更新確認", command=self.check_update_async,
            bg="#dbeafe", fg="#1e40af", bd=0, padx=10, pady=5, font=("Yu Gothic UI", 9, "bold")
        )
        self.btn_update.pack(side="left", padx=6)
        tk.Button(
            btn_frame, text="❌ 終了", command=self.stop,
            bg="#fca5a5", fg="#7f1d1d", bd=0, padx=10, pady=5, font=("Yu Gothic UI", 9, "bold")
        ).pack(side="right")

        self.root.protocol("WM_DELETE_WINDOW", self.stop)
        self._last_seen_pub = ""
        self.root.after(3600 * 1000, self._hourly_update_tick)

    def _hourly_update_tick(self):
        if self.stopped:
            return
        self.check_update_async(silent_if_latest=True)
        self.root.after(3600 * 1000, self._hourly_update_tick)

    def check_update_async(self, silent_if_latest=False):
        import threading
        def _run():
            try:
                if not silent_if_latest:
                    self.set_status("🔄 最新版を確認しています...", 40)
                req = urllib.request.Request(RELEASE_API, headers={"User-Agent": "FRS-ResidentOCR"})
                with urllib.request.urlopen(req, timeout=8) as r:
                    data = json.loads(r.read().decode("utf-8"))
                pub = data.get("published_at", "")
                if not self._last_seen_pub:
                    self._last_seen_pub = pub
                assets = data.get("assets") or []
                exe_asset = next((a for a in assets if a.get("name") == "UmaSkillFactor_OCR.exe"), None) or next((a for a in assets if a.get("name", "").endswith(".exe")), None)
                rel_name = data.get("name", "")
                is_same_ver = (f"v{APP_VERSION}" in rel_name)
                if is_same_ver or not exe_asset:
                    if not silent_if_latest:
                        self.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] ℹ️ 最新版 (v{APP_VERSION}) はすでに適用済みです")
                        self.set_status("👀 画面を見守っています...", 15)
                    return
                dl_url = exe_asset.get("browser_download_url")
                if getattr(sys, "frozen", False) and dl_url:
                    from tkinter import messagebox
                    if messagebox.askyesno("アップデート確認", "新しいバージョンが見つかりました！\n自動でダウンロードして更新・再起動しますか？"):
                        self.set_status("⬇️ 最新版をダウンロード中...", 75)
                        cur_exe = sys.executable
                        cur_dir = os.path.dirname(cur_exe)
                        asset_name = exe_asset.get("name") or os.path.basename(cur_exe)
                        target_exe = os.path.join(cur_dir, asset_name)
                        new_exe = target_exe + ".new"
                        urllib.request.urlretrieve(dl_url, new_exe)
                        bat_path = os.path.join(cur_dir, "_frs_update.bat")
                        with open(bat_path, "w", encoding="utf-8") as bf:
                            bf.write(
                                f'@echo off\r\n'
                                f'timeout /t 2 /nobreak > nul\r\n'
                                f'for /L %%i in (1,1,5) do (\r\n'
                                f'  move /y "{new_exe}" "{target_exe}" >nul 2>&1 && goto :moved\r\n'
                                f'  timeout /t 1 /nobreak > nul\r\n'
                                f')\r\n'
                                f':moved\r\n'
                                f'for %%F in ("{cur_dir}\\UmaSkillFactor_OCR*.exe") do (\r\n'
                                f'  if /i not "%%~fF"=="{target_exe}" del /f /q "%%~fF" >nul 2>&1\r\n'
                                f')\r\n'
                                f'start "" "{target_exe}"\r\n'
                                f'del "%~f0"\r\n'
                            )
                        import subprocess
                        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("_MEI")}
                        subprocess.Popen(["cmd", "/c", bat_path], env=clean_env, creationflags=0x08000000)
                        self.stop()
                else:
                    if not silent_if_latest:
                        self.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] ✅ 最新版を確認しました ({pub[:10]})")
                        self.set_status("👀 画面を見守っています...", 15)
            except Exception as ex:
                if not silent_if_latest:
                    self.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] ⚠️ 更新確認エラー: {ex}")
                    self.set_status("👀 画面を見守っています...", 15)
        threading.Thread(target=_run, daemon=True).start()

    def toggle_pause(self):
        self.paused = not self.paused
        self.btn_pause.config(text="▶️ 再開" if self.paused else "⏸️ 一時停止")
        self.set_status("⏸️ おやすみ中（さいかいを押すと戻ります）" if self.paused else "👀 画面を見守っています...", 0)

    def stop(self):
        self.stopped = True
        try:
            self.root.destroy()
        except Exception:
            pass

    def set_status(self, text, pct=0):
        if self.stopped:
            return
        try:
            self.root.after(0, lambda: (self.lbl_state.config(text=text), self.prog.config(value=pct)))
        except Exception:
            pass

    def add_log(self, msg, stats_text=None):
        if self.stopped:
            return
        def _upd():
            self.txt_log.insert("1.0", f"{msg}\n")
            if stats_text:
                self.lbl_stats.config(text=stats_text)
        try:
            self.root.after(0, _upd)
        except Exception:
            pass


def capture_uma_window():
    """ウマ娘ウィンドウを探し、裏に隠れていても直接キャプチャする（見つからなければ None）"""
    try:
        import ctypes
        from ctypes import wintypes
        from PIL import Image

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        target_hwnd = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_cb(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.lower()
            if "umamusume" in title or "ウマ娘" in title:
                target_hwnd.append(hwnd)
                return False
            return True

        user32.EnumWindows(enum_cb, 0)
        if not target_hwnd:
            return None
        hwnd = target_hwnd[0]
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w < 100 or h < 100:
            return None

        hwnd_dc = user32.GetWindowDC(hwnd)
        mfc_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
        old_bmp = gdi32.SelectObject(mfc_dc, bmp)
        # PW_RENDERFULLCONTENT = 2 (裏に隠れていても描画内容を取得)
        ok = user32.PrintWindow(hwnd, mfc_dc, 2)
        if not ok:
            ok = user32.PrintWindow(hwnd, mfc_dc, 0)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
            ]

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0
        raw = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mfc_dc, bmp, 0, h, raw, ctypes.byref(bmi), 0)

        gdi32.SelectObject(mfc_dc, old_bmp)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mfc_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)

        if not ok:
            return None
        im = Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1)
        # 真っ黒（最小化など）の場合は None を返して通常キャプチャにフォールバック
        from PIL import ImageStat
        if sum(ImageStat.Stat(im.resize((16, 16))).mean) < 6.0:
            return None
        return im
    except Exception:
        return None


def main():
    print("============================================================")
    print("  🏇 UmaSkillFactor 専用 軽量・常駐型 OCR ツール")
    print(f"  送信先: {API_URL}")
    print(f"  監視間隔: {POLL_SEC} 秒 (Ctrl+C で終了)")
    print("============================================================")
    try:
        import mss
        import tempfile
        from PIL import Image, ImageChops, ImageStat
        import threading
    except ImportError as e:
        print(f"⚠️ 必要なライブラリが見つかりません: {e}")
        sys.exit(1)

    gui = None
    try:
        gui = ResidentStatusGui()
    except Exception:
        gui = None

    tray_icon = start_tray_icon_if_available()

    def worker_loop():
        if gui:
            gui.set_status("👀 画面を見守っています（ウマ娘の画面を開くと自動記録します）", 15)
            gui.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] 🚀 監視を開始しました")
        last_sig = ""
        prev_thumb = None
        sent_count = 0
        tmp_png = os.path.join(os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else tempfile.gettempdir(), "_uma_ocr_cap.png")
        with mss.mss() as sct:
            monitor = sct.monitors[1]
            while not (gui and gui.stopped):
                if gui and gui.paused:
                    time.sleep(0.5)
                    continue
                try:
                    pil_img = capture_uma_window()
                    if pil_img is None:
                        shot = sct.grab(monitor)
                        pil_img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    thumb = pil_img.resize((64, 36)).convert("L")
                    if prev_thumb is not None:
                        diff_img = ImageChops.difference(thumb, prev_thumb)
                        diff = sum(ImageStat.Stat(diff_img).mean) / 1.0
                        if diff < 2.2:
                            if gui:
                                gui.set_status("💤 画面変化なし（省エネ待機中）", 5)
                            time.sleep(POLL_SEC)
                            continue
                    prev_thumb = thumb

                    if gui:
                        gui.set_status("🔍 画面変化を検知！文字を読み取り中...", 60)
                    pil_img.save(tmp_png)
                    txt = run_windows_ocr(tmp_png)

                    # 🗑️ 移籍画面を検知したら自動削除！
                    if is_transfer_screen(txt):
                        fan_m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{5,10})\s*人", txt)
                        del_fans = int(fan_m.group(1).replace(",", "")) if fan_m else 0
                        if gui:
                            gui.set_status("🗑️ 移籍を検知！データを自動削除中...", 85)
                        delete_from_site(del_fans)
                        msg = f"[{datetime.now().strftime('%H:%M:%S')}] 🗑️ 移籍検知によりデータを自動削除しました"
                        print(msg)
                        if gui:
                            gui.set_status("✅ 移籍データの削除完了！", 100)
                            gui.add_log(msg)
                        time.sleep(POLL_SEC)
                        continue

                    parsed = parse_ocr_payload(txt)
                    if parsed:
                        sig = json.dumps(parsed["hallRecord"], sort_keys=True, ensure_ascii=False)
                        if sig != last_sig:
                            last_sig = sig
                            if gui:
                                gui.set_status("☁️ サイトへデータ送信中...", 88)
                            upload_to_site(parsed)
                            sent_count += 1
                            msg = f"[{datetime.now().strftime('%H:%M:%S')}] ✅ 送信完了 (ファン:{parsed['fans']:,}人 / G1:{len(parsed['hallRecord']['g1Races'])}件 / 因子:{len(parsed['hallRecord']['factors'])}個)"
                            print(msg)
                            if gui:
                                gui.set_status("✅ データ送信完了！次の画面を待機中...", 100)
                                gui.add_log(msg, f"送信回数: {sent_count}回 ｜ 最終ファン数: {parsed['fans']:,}人")
                    else:
                        if gui:
                            gui.set_status("📡 画面を待機・監視中...", 15)
                except Exception as ex:
                    msg = str(ex)
                    if "No space left on device" in msg or "Errno 28" in msg:
                        msg_ja = "PCの空き容量がいっぱいです（ゴミ箱や不要ファイルを整理してください）"
                    elif "timed out" in msg:
                        msg_ja = "読み取りがタイムアウトしました（少し待って再試行します）"
                    elif "Permission" in msg or "Errno 13" in msg:
                        msg_ja = "フォルダへのアクセス許可がありません"
                    else:
                        msg_ja = f"一時的なエラー ({msg[:60]})"
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] ⚠️ 待機中: {msg_ja}")
                    if gui:
                        gui.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] ⚠️ 待機中: {msg_ja}")
                time.sleep(POLL_SEC)

    t = threading.Thread(target=worker_loop, daemon=True)
    t.start()
    if gui:
        gui.root.mainloop()
    else:
        try:
            while t.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n⏹️ 常駐OCRツールを終了しました。")


if __name__ == "__main__":
    main()
