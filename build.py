import argparse
import subprocess
import sys
import os
import shutil
import tempfile
import uuid

# --install: ビルドした exe を PATH の通った所へ置く。決定順:
#   --install-dir 引数 > 環境変数 AGENT_INSTALL_DIR > 既定 %USERPROFILE%\.local\bin (= ~/.local/bin)
# C:\bin などマシン固有の置き先はリポジトリの既定に焼き込まない(環境変数で各自が与える)。
# 既定 ~/.local/bin は移植性のある値(OSS 化・クロス PF でも破綻しない)。
def resolve_install_dir(install_dir_arg):
    if install_dir_arg:
        return install_dir_arg
    env = os.environ.get('AGENT_INSTALL_DIR')
    if env:
        return env
    return os.path.join(os.path.expanduser('~'), '.local', 'bin')


# ホットスワップ: 起動中の exe は上書き・削除できないが、リネームはできる(Windows)。
# 旧 exe を `showmd.exe.old.<uid>` へ退避してから新 exe を置く。起動中のウィンドウは
# 旧版のまま動き続け、次に起動したものから新版になる(閉じる必要がない)。
# 退避した旧版は、掴まれていなければ消す。まだ起動中で消せないものは次回のビルドで消す。
def purge_old_exes(dest_dir, exe_name):
    prefix = exe_name + '.old.'
    try:
        names = os.listdir(dest_dir)
    except OSError:
        return
    for name in names:
        if name.startswith(prefix):
            try:
                os.remove(os.path.join(dest_dir, name))
            except OSError:
                pass  # まだ起動中。次回に消す


def hot_swap_copy(src, dest):
    """src を dest へ置く。dest が起動中でも置ける。戻り値: 退避が起きたか。"""
    dest_dir = os.path.dirname(os.path.abspath(dest))
    exe_name = os.path.basename(dest)
    purge_old_exes(dest_dir, exe_name)
    swapped = False
    try:
        shutil.copy2(src, dest)
    except PermissionError:
        # 起動中で上書きできない -> 旧 exe を脇へ退避して置き直す
        old = f"{dest}.old.{uuid.uuid4().hex[:8]}"
        os.replace(dest, old)
        shutil.copy2(src, dest)
        swapped = True
    purge_old_exes(dest_dir, exe_name)
    return swapped


def running_showmd_pids():
    """起動中の showmd.exe の PID 一覧(取れなければ空)。"""
    if os.name != 'nt':
        return []
    try:
        out = subprocess.run(
            ['tasklist', '/FI', 'IMAGENAME eq showmd.exe', '/FO', 'CSV', '/NH'],
            capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        cols = [c.strip('"') for c in line.split('","')]
        if len(cols) > 1 and cols[0].lower().startswith('showmd.exe'):
            pids.append(cols[1].strip('"'))
    return pids


def place_exe(src, dest, label):
    """hot_swap_copy を呼んで結果を表示する。成功なら True。"""
    try:
        swapped = hot_swap_copy(src, dest)
    except Exception as e:
        print(f"Error {label} {dest}: {e}")
        return False
    note = " (hot-swapped: running instance kept on the old build)" if swapped else ""
    print(f"{label}: {dest}{note}")
    return True


def main():
    parser = argparse.ArgumentParser(description='Build showmd.exe')
    parser.add_argument('--install', action='store_true',
                        help='built exe を PATH の通った所へ置く')
    parser.add_argument('--install-dir', default=None,
                        help='置き先(省略時: env AGENT_INSTALL_DIR > 既定 ~/.local/bin)')
    args = parser.parse_args()
    # 仮想環境の python のパスを取得
    # pyinstaller.exe（pip が生成するコンソールスクリプトのランチャー）はインストール時点の
    # python.exe の絶対パスを埋め込む。venv を OneDrive 配下など別パスで作成した後に
    # プロジェクトを移動すると、埋め込まれたパスが存在しなくなり
    # "Fatal error in launcher" で起動できなくなる。venv 本体の python.exe を
    # `-m PyInstaller` で呼べばこの問題を避けられる。
    if os.name == 'nt':
        python_bin = os.path.join('.venv', 'Scripts', 'python.exe')
    else:
        python_bin = os.path.join('.venv', 'bin', 'python')

    if not os.path.exists(python_bin):
        print(f"Error: Python venv not found at {python_bin}. Please install dependencies first.")
        sys.exit(1)

    print("Building showmd.exe...")

    # 不要な標準ライブラリのモジュールや、webviewで使用しないコンポーネントを除外する
    excludes = [
        'unittest', 'pdb', 'difflib', 'doctest',
        'sqlite3', 'pygments',  # markdownのコードハイライトで使われるが、今回は標準スタイルでいくので除外
    ]

    # OneDriveの同期競合による PermissionError を回避するため、
    # ビルド作業用ディレクトリと出力先をシステムのテンポラリフォルダに設定する
    temp_dir = tempfile.gettempdir()
    workpath = os.path.join(temp_dir, 'showmd_build')
    distpath = os.path.join(temp_dir, 'showmd_dist')

    # 以前の一時フォルダが残っていれば削除しておく
    for path in [workpath, distpath]:
        if os.path.exists(path):
            try:
                shutil.rmtree(path)
            except Exception as e:
                print(f"Warning: Failed to clean old temp path {path}: {e}")

    cmd = [
        python_bin,
        '-m', 'PyInstaller',
        '--onefile',
        '--clean',
        '-n', 'showmd',
        '--workpath', workpath,
        '--distpath', distpath,
        # latex2mathml は unimathsymbols.txt をランタイムに読むため、
        # データファイルごと同梱する必要がある（--collect-all で一括収集）
        '--collect-all', 'latex2mathml',
        # Markdown拡張は文字列名で動的ロードされ PyInstaller が静的解析で見つけられない。
        # 明示的に収集しないと実行時に ModuleNotFoundError になる。
        '--collect-submodules', 'pymdownx',
        '--collect-submodules', 'markdown.extensions',
    ]

    for ex in excludes:
        cmd.extend(['--exclude-module', ex])

    cmd.append('showmd.py')

    print(f"Running: {' '.join(cmd)}")
    result = subprocess.run(cmd)

    if result.returncode == 0:
        print("Build successful!")
        exe_path = os.path.join(distpath, 'showmd.exe')
        if os.path.exists(exe_path):
            size_mb = os.path.getsize(exe_path) / (1024 * 1024)
            print(f"Generated EXE size: {size_mb:.2f} MB")
            
            # dist からカレントディレクトリへ置く(起動中でもホットスワップで置ける)
            place_exe(exe_path, os.path.join('.', 'showmd.exe'), 'Copied to')

            # --install: PATH の通った所へ置く(決定順は resolve_install_dir を参照)
            if args.install:
                install_dir = resolve_install_dir(args.install_dir)
                try:
                    os.makedirs(install_dir, exist_ok=True)
                except Exception as e:
                    print(f"Error creating {install_dir}: {e}")
                    install_ok = False
                else:
                    install_ok = place_exe(exe_path, os.path.join(install_dir, 'showmd.exe'), 'Installed')
                if install_ok:
                    path_dirs = [d.rstrip(os.sep) for d in os.environ.get('PATH', '').split(os.pathsep)]
                    if install_dir.rstrip(os.sep) not in path_dirs:
                        print(f"WARN: {install_dir} is not on PATH (this process)")
                    pids = running_showmd_pids()
                    if pids:
                        print(f"NOTE: showmd.exe is running (PID {', '.join(pids)}). "
                              "Those windows stay on the old build; reopen them to use the new one.")
                else:
                    sys.exit(1)
    else:
        print("Build failed.")

    # ビルド完了後に一時フォルダをクリーンアップ
    for path in [workpath, distpath]:
        if os.path.exists(path):
            try:
                shutil.rmtree(path)
            except Exception:
                pass

    if result.returncode != 0:
        sys.exit(result.returncode)

if __name__ == '__main__':
    main()
