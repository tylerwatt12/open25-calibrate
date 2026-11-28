"""Package the Windows folder with portable forward-slash ZIP entry names."""
from pathlib import Path
import sys
import zipfile


def package(folder, archive):
    folder=Path(folder);archive=Path(archive)
    if not (folder/'Open25SDRCalibrate.exe').is_file():
        raise ValueError('Application folder must contain Open25SDRCalibrate.exe')
    files=sorted(path for path in folder.rglob('*') if path.is_file())
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as output:
        for path in files:
            output.write(path,(Path(folder.name)/path.relative_to(folder)).as_posix())
    print(f'Packaged {len(files)} files: {archive}')


if __name__=='__main__':
    if len(sys.argv) not in (1,3):raise SystemExit('Usage: package-windows.py [application-folder output.zip]')
    package(*(sys.argv[1:] or ['dist/Open25SDRCalibrate','dist/Open25SDRCalibrate-windows-x64.zip']))
