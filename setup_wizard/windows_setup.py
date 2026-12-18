"""Double-click Windows setup: prepares WSL Ubuntu, then opens the setup wizard window.

Build: py -m PyInstaller --onefile --windowed --name TaemongWorldSetup setup_wizard/windows_setup.py
"""
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from threading import Thread
from tkinter import messagebox

if not getattr(sys, 'frozen', False):
    sys.path[:0] = [str(Path(__file__).resolve().parent)]

REPO = os.environ.get('TAEMONG_REPO', 'https://github.com/Se0taeh0/Taemong_World.git')
PACKAGES = 'git curl ca-certificates xz-utils python3 python3-venv python3-tk'
HIDE = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def run(args, timeout=1800, stdin=None):
    return subprocess.run(args, input=stdin, capture_output=True, timeout=timeout, creationflags=HIDE)


def text(raw):
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff') or raw[1:2] == b'\x00':
        return raw.decode('utf-16-le', 'ignore').replace('﻿', '')
    return raw.decode('utf-8', 'ignore')


def ubuntu():
    try:
        out = run(['wsl.exe', '-l', '-q'], 60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    names = [n.strip() for n in text(out.stdout).splitlines() if n.strip()]
    return next((n for n in names if n.lower().startswith('ubuntu')), None)


def sh(distro, script, root=False, timeout=1800):
    # Feed the script on stdin: Windows argument quoting mangles quotes and $(...).
    args = ['wsl.exe', '-d', distro] + (['-u', 'root'] if root else []) + ['--', 'bash', '-s']
    res = run(args, timeout, script.replace('\r', '').encode())
    return res.returncode, text(res.stdout + res.stderr).strip()


class Setup:
    def __init__(self, root):
        self.root = root
        root.title('Taemong World 설치')
        root.geometry('520x220')
        self.label = tk.Label(root, text='준비 중…', font=('Malgun Gothic', 12), wraplength=480, justify='left')
        self.label.pack(expand=True, padx=20, pady=20)
        Thread(target=self.prepare, daemon=True).start()

    def say(self, msg):
        self.root.after(0, self.label.config, {'text': msg})

    def fail(self, msg):
        self.root.after(0, lambda: (messagebox.showerror('Taemong World 설치', msg), self.root.destroy()))

    def prepare(self):
        self.say('WSL Ubuntu 확인 중…')
        distro = ubuntu()
        if not distro:
            self.root.after(0, self.offer_wsl)
            return
        self.say('Ubuntu 기본 프로그램 확인 중… (처음엔 몇 분 걸려)')
        code, out = sh(distro, f'dpkg -s {PACKAGES} >/dev/null 2>&1 || '
                               f'(apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y {PACKAGES})',
                       root=True)
        if code:
            return self.fail('Ubuntu 패키지 설치 실패\n\n' + out[-800:])
        self.say('Taemong World 내려받는 중…')
        code, out = sh(distro, 'H=$(getent passwd "$(id -un)" | cut -d: -f6); export HOME="$H"; cd "$H"; '
                               f'if [ -d "$H/Taemong_World/.git" ]; then git -C "$H/Taemong_World" pull --ff-only; '
                               f'else git clone --depth 1 {REPO} "$H/Taemong_World"; fi; '
                               'grep -qs "HOME/.local/bin" "$H/.bashrc" || echo \'export PATH="$HOME/.local/bin:$PATH"\' >> "$H/.bashrc"; '
                               'echo "HOME=$H"')
        home = next((l[5:] for l in out.splitlines() if l.startswith('HOME=/')), '')
        if code or not home:
            return self.fail('내려받기 실패\n\n' + out[-800:])
        script = '\\\\wsl.localhost\\' + distro + home.replace('/', '\\') + '\\Taemong_World\\setup_wizard\\wizard_windows.py'
        os.environ['TAEMONG_WSL_SCRIPT'] = script
        self.root.after(0, self.open_wizard)

    def offer_wsl(self):
        if not messagebox.askyesno('Taemong World 설치',
                                   'Taemong World는 WSL Ubuntu 위에서 돌아가.\n지금 Ubuntu를 설치할까?\n'
                                   '(관리자 권한 창이 뜨고, 끝나면 재부팅 후 Ubuntu 사용자 이름·비밀번호를 정한 다음 이 프로그램을 다시 실행해 줘)'):
            self.root.destroy()
            return
        subprocess.Popen(['powershell.exe', '-NoProfile', '-Command',
                          'Start-Process wsl.exe -ArgumentList "--install","-d","Ubuntu" -Verb RunAs'])
        self.root.destroy()

    def open_wizard(self):
        from wizard_gui import Window
        from wizard_windows import WindowsBridge
        self.label.destroy()
        self.root.geometry('')
        Window(self.root, WindowsBridge())


def main():
    root = tk.Tk()
    Setup(root)
    root.mainloop()


if __name__ == '__main__':
    main()
