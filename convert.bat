@echo off
rem Drop files or folders on this file to convert them. The results go beside them.
setlocal
if "%~1"=="" goto help
set PYTHON=python
where /q py
if not errorlevel 1 set PYTHON=py -3
%PYTHON% "%~dp0convert.py" %*
goto end
:help
echo Drop .4ds, .5ds, .6ds, tree.klz or effects.bin files, or whole folders, on this file.
echo For more choices run: python convert.py --help
:end
pause
