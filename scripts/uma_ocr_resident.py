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
APP_VERSION = "2026-12-03-r5"
RELEASE_API = "https://api.github.com/repos/MonikuBalling/FRS-ResidentOCR/releases/latest"

G1_RACES = [
    "フェブラリーS", "高松宮記念", "大阪杯", "桜花賞", "皐月賞", "天皇賞(春)",
    "NHKマイルC", "ヴィクトリアマイル", "オークス", "日本ダービー", "安田記念", "宝塚記念",
    "スプリンターズS", "秋華賞", "菊花賞", "天皇賞(秋)", "エリザベス女王杯", "マイルCS",
    "ジャパンC", "チャンピオンズC", "阪神JF", "朝日杯FS", "有馬記念", "ホープフルS",
    "東京大賞典", "帝王賞", "JBCクラシック", "JBCスプリント", "JBCレディスクラシック"
]


def parse_ocr_payload(text: str):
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

    if fans <= 0 and not g1_races and not factors:
        return None

    ym = datetime.now().strftime("%Y-%m")
    ymd = datetime.now().strftime("%Y-%m-%d")
    return {
        "hallRecord": {
            "id": f"res_{int(time.time())}",
            "dateStr": ymd,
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
    """ゲーム内の『虹蹄鉄』風のクッキリしたドット絵アイコン画像を生成（背景透過）"""
    from PIL import Image
    # 16x16 ドット絵パターン (.:透過, G:金縁, W:釘穴/ハイライト, 1-6:虹グラデ)
    grid = [
        "................",
        "..GGG......GGG..",
        ".G111G....G666G.",
        ".G1W1G....G6W6G.",
        ".G222G....G555G.",
        ".G2W2G....G5W5G.",
        ".G333G....G444G.",
        ".G333G....G444G.",
        "..G44G....G33G..",
        "..G4W4G..G3W3G..",
        "...G55GGGG22G...",
        "...G55666622G...",
        "....GG6666GG....",
        "......GGGG......",
        "................",
        "................",
    ]
    palette = {
        ".": (0, 0, 0, 0),
        "G": (234, 179, 8, 255),     # ゴールド縁取り
        "W": (255, 255, 255, 255),   # 釘穴・キラキラ
        "1": (244, 63, 94, 255),     # ローズピンク
        "2": (249, 115, 22, 255),    # オレンジ
        "3": (250, 204, 21, 255),    # イエロー
        "4": (34, 197, 94, 255),     # グリーン
        "5": (56, 189, 248, 255),    # シアン
        "6": (168, 85, 247, 255),    # パープル
    }
    small = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    px = small.load()
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            px[x, y] = palette.get(ch, (0, 0, 0, 0))
    return small.resize((64, 64), Image.Resampling.NEAREST)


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
        self.root.title("うまむすめ記録サポーター")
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
                exe_asset = next((a for a in assets if a.get("name", "").endswith(".exe")), None)
                has_new = bool(exe_asset and pub and pub != self._last_seen_pub) or (not silent_if_latest and bool(exe_asset))
                if not has_new:
                    if not silent_if_latest:
                        self.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] ℹ️ 最新版はすでに適用済みです")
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
                        subprocess.Popen(["cmd", "/c", bat_path], creationflags=0x08000000)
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
        return Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1)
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
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] ⚠️ 待機中: {ex}")
                    if gui:
                        gui.add_log(f"[{datetime.now().strftime('%H:%M:%S')}] ⚠️ 待機中: {ex}")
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
