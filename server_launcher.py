"""服务端 exe 入口（PyInstaller 以本文件为启动脚本）。

默认打开图形界面；加 --console 则以无界面方式运行（适合做成 Windows 服务/脚本托管）：
    VoiceServer.exe                              # 图形界面
    VoiceServer.exe --console --protocol http     # 控制台模式
    VoiceServer.exe --config config.8gb.yaml      # 界面里预选配置
"""
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 崩溃现场记录（C 扩展段错误时也能拿到 Python 栈）
try:
    import faulthandler

    _CRASH_FP = (ROOT / "server_crash.log").open("w", buffering=1)
    faulthandler.enable(_CRASH_FP)
except Exception:
    pass


def main() -> None:
    argv = sys.argv[1:]
    console = "--console" in argv or os.environ.get("QWEN_SERVER_CONSOLE") == "1"
    if console:
        sys.argv = [sys.argv[0]] + [a for a in argv if a != "--console"]
        if sys.stdout is None or sys.stderr is None:  # 无控制台启动（如 windowed exe）
            try:
                fp = (ROOT / "server_console.log").open("a", encoding="utf-8", buffering=1)
                sys.stdout = sys.stdout or fp
                sys.stderr = sys.stderr or fp
            except Exception:
                pass
        from server.main import main as run_console

        run_console()
    else:
        # 打包为控制台程序（windowed 模式下 ctranslate2/torch 缺少 std 句柄会崩溃），
        # 这里把黑框隐藏掉，用户看到的就是纯图形界面。
        if sys.platform == "win32":
            try:
                import ctypes

                hwnd = ctypes.windll.kernel32.GetConsoleWindow()
                if hwnd:
                    ctypes.windll.user32.ShowWindow(hwnd, 0)
            except Exception:
                pass
        from server.gui import main as run_gui

        run_gui()


if __name__ == "__main__":
    try:
        main()
    except Exception:  # 打包后没有控制台，异常写文件便于排查
        try:
            with (ROOT / "server_error.log").open("a", encoding="utf-8") as fp:
                traceback.print_exc(file=fp)
        except Exception:
            pass
        raise